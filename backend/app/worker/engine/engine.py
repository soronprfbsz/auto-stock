"""Trading Engine 메인 루프"""

import asyncio
import json
import time
from datetime import datetime, timedelta, timezone

import redis.asyncio as aioredis
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.ai_log.model import AiDecision
from app.api.setting.repository import SettingRepository
from app.api.stock.model import WatchedStock
from app.api.trade.model import Trade as TradeModel
from app.config import settings
from app.external.kis.auth import KisAuth, get_trading_mode
from app.external.kis.domestic_stock import KisDomesticStock
from app.external.kis.rest_client import KisRestClient
from app.worker.engine.ai_advisor.config import create_ai_advisor
from app.worker.engine.executor.order_manager import OrderManager
from app.worker.engine.executor.portfolio import PortfolioManager
from app.worker.engine.executor.risk_manager import RiskManager, calculate_net_profit
from app.worker.engine.exit_manager import ExitManager
from app.worker.engine.indicators.atr import AtrIndicator
from app.worker.engine.strategies.registry import create_strategy

logger = structlog.get_logger()

STREAM_KEY = "stream:market:tick"
CONSUMER_GROUP = "trading-engine"
CONSUMER_NAME = "engine-1"

# 종목당 AI 호출 쿨다운 (초)
AI_CALL_COOLDOWN_SEC = 60

# 시초가 후 신규 진입 대기 시간 (분) — KST 09:00~09:30 거래 금지
MARKET_OPEN_BUFFER_MIN = 30

# 장마감 강제 청산 시각 (KST)
MARKET_CLOSE_EXIT_HOUR = 15
MARKET_CLOSE_EXIT_MIN = 20

KST = timezone(timedelta(hours=9))


class TradingEngine:
    """매매 판단 + 주문 실행 엔진"""

    def __init__(self, db: AsyncSession, redis_client: aioredis.Redis) -> None:
        self._db = db
        self._redis = redis_client
        self._is_running = False

        # KIS 클라이언트 (start에서 모드 기반으로 초기화)
        self._kis_stock: KisDomesticStock | None = None
        self._order_manager: OrderManager | None = None
        self._portfolio = PortfolioManager(db)

        # AI
        self._ai_advisor = create_ai_advisor()

        # 설정 기반 모듈 (start에서 로드)
        self._strategy = None
        self._risk_manager = None
        self._exit_manager = None

        # 캐시: 종목코드 → {prices, volumes, highs, lows}
        self._tick_cache: dict[str, dict[str, list]] = {}

        # 누적 거래량 캐시: 종목코드 → 이전 누적 거래량 (구간 거래량 계산용)
        self._prev_acc_volume: dict[str, int] = {}

        # AI 호출 쿨다운: 종목코드 → 마지막 AI 호출 timestamp
        self._last_ai_call: dict[str, float] = {}

        # 종목코드 → 종목명 캐시 (WatchedStock 테이블에서 로드)
        self._stock_name_cache: dict[str, str] = {}

    async def _load_config(self) -> None:
        """DB에서 활성 전략/리스크/청산 설정 로드"""
        repo = SettingRepository(self._db)

        # 전략 설정
        strategy_cfg = await repo.find_active_strategy_config("strategy")
        if strategy_cfg:
            config = strategy_cfg.config
            self._strategy = create_strategy(
                strategy_type=config.get("strategy_type", "default"),
                indicator_config=config.get("indicators", {}),
                ai_advisor=self._ai_advisor,
                trading_rules=await self._load_trading_rules(repo),
                strategy_params=config,
            )
            exit_config = config.get("exit_rules", {})
            self._exit_manager = ExitManager(exit_config)
            logger.info("전략 설정 로드", name=strategy_cfg.name, type=config.get("strategy_type"))
        else:
            from app.worker.engine.indicators.registry import create_default_registry
            from app.worker.engine.strategies.default import DefaultStrategy

            registry = create_default_registry()
            self._strategy = DefaultStrategy(registry, self._ai_advisor, [])
            self._exit_manager = ExitManager()
            logger.info("기본 전략 사용 (DB 설정 없음)")

        # 리스크 설정
        risk_cfg = await repo.find_active_strategy_config("risk")
        risk_config = risk_cfg.config if risk_cfg else {}
        self._risk_manager = RiskManager(risk_config)

    async def _load_stock_names(self) -> None:
        """WatchedStock 테이블에서 종목코드→종목명 매핑을 로드한다."""
        result = await self._db.execute(
            select(WatchedStock.stock_code, WatchedStock.stock_name)
            .where(WatchedStock.is_active)
        )
        self._stock_name_cache = {row.stock_code: row.stock_name for row in result.all()}
        logger.info("종목명 캐시 로드", count=len(self._stock_name_cache))

    def _get_stock_name(self, stock_code: str) -> str:
        """종목코드에 대한 종목명을 반환한다. 캐시에 없으면 종목코드 반환."""
        return self._stock_name_cache.get(stock_code, stock_code)

    async def _load_trading_rules(self, repo: SettingRepository) -> list[dict]:
        rules = await repo.find_active_rules()
        return [{"name": r.name, "type": r.rule_type, "config": r.rule_config} for r in rules]

    async def _init_kis_client(self) -> None:
        """Redis에서 거래 모드를 읽어 KIS 클라이언트 초기화"""
        mode = await get_trading_mode(self._redis)
        auth = KisAuth(redis_client=self._redis, mode=mode)
        rest_client = KisRestClient(auth)
        self._kis_stock = KisDomesticStock(rest_client)
        self._order_manager = OrderManager(self._kis_stock, self._db)
        logger.info("KIS 클라이언트 초기화", mode=mode)

    async def start(self) -> None:
        """엔진 시작"""
        self._is_running = True
        logger.info("Trading Engine 시작")

        await self._init_kis_client()
        await self._load_config()
        await self._load_stock_names()
        await self._redis.set("engine:status", "running")

        try:
            await self._redis.xgroup_create(STREAM_KEY, CONSUMER_GROUP, id="0", mkstream=True)
        except Exception:
            pass

        while self._is_running:
            try:
                # Redis 플래그로 엔진 일시 정지 제어
                engine_status = await self._redis.get("engine:status")
                if engine_status == "stopped":
                    await asyncio.sleep(1)
                    continue

                messages = await self._redis.xreadgroup(
                    CONSUMER_GROUP,
                    CONSUMER_NAME,
                    {STREAM_KEY: ">"},
                    count=10,
                    block=1000,
                )
                for stream, entries in messages:
                    for msg_id, data in entries:
                        await self._process_tick(data)
                        await self._redis.xack(STREAM_KEY, CONSUMER_GROUP, msg_id)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("Trading Engine 오류", error=str(e))
                await asyncio.sleep(1)

        logger.info("Trading Engine 종료")

    async def stop(self) -> None:
        self._is_running = False

    async def _process_tick(self, data: dict) -> None:
        """틱 데이터 처리 → 청산 체크 → 매매 판단 → 주문 실행"""
        stock_code = data.get("stock_code", "")
        current_price = int(data.get("current_price", 0))
        accumulated_volume = int(data.get("accumulated_volume", 0))
        high_price = float(data.get("high_price", current_price))
        low_price = float(data.get("low_price", current_price))

        if not stock_code or current_price <= 0:
            return

        # 누적 거래량 → 구간 거래량 변환
        prev_acc = self._prev_acc_volume.get(stock_code, 0)
        if prev_acc > 0 and accumulated_volume >= prev_acc:
            interval_volume = accumulated_volume - prev_acc
        else:
            interval_volume = int(data.get("volume", 0))
        self._prev_acc_volume[stock_code] = accumulated_volume

        # 틱 캐시 업데이트
        if stock_code not in self._tick_cache:
            self._tick_cache[stock_code] = {"prices": [], "volumes": [], "highs": [], "lows": []}
        cache = self._tick_cache[stock_code]
        cache["prices"].insert(0, float(current_price))
        cache["volumes"].insert(0, interval_volume)
        cache["highs"].insert(0, high_price)
        cache["lows"].insert(0, low_price)
        for key in cache:
            cache[key] = cache[key][:200]

        # 0. 장마감 강제 청산 (KST 15:20 이후 모든 보유 종목 매도)
        holding = await self._portfolio.get_holding(stock_code)
        now_kst = datetime.now(KST)
        if holding and now_kst.hour == MARKET_CLOSE_EXIT_HOUR and now_kst.minute >= MARKET_CLOSE_EXIT_MIN:
            logger.info("장마감 강제 청산", stock_code=stock_code)
            trade = await self._order_manager.execute_sell(
                stock_code, data.get("stock_name", stock_code),
                holding.quantity, 0, estimated_price=current_price,
            )
            if trade.status in ("filled", "simulated"):
                await self._portfolio.update_after_sell(stock_code, holding.quantity, current_price)
                self._exit_manager.clear(stock_code)
            return

        # 1. 보유 종목 청산 체크 (AI 호출 없이 즉시)
        if holding and self._exit_manager:
            atr_value = 0.0
            if len(cache["prices"]) >= 15:
                atr_indicator = AtrIndicator(period=14)
                atr_data = atr_indicator.calculate(cache["prices"], highs=cache["highs"], lows=cache["lows"])
                atr_value = atr_data.get("atr", 0) or 0

            self._exit_manager.update_trailing(stock_code, current_price)

            exit_signal = self._exit_manager.check_exit(
                stock_code,
                current_price,
                float(holding.average_buy_price),
                atr_value,
            )
            if exit_signal:
                stock_name = self._get_stock_name(stock_code)
                trade = await self._order_manager.execute_sell(
                    stock_code,
                    stock_name,
                    holding.quantity,
                    current_price,
                )
                if trade.status == "filled":
                    await self._portfolio.update_after_sell(stock_code, holding.quantity, current_price)
                    profit = calculate_net_profit(
                        float(holding.average_buy_price), float(current_price), holding.quantity
                    )
                    exit_total_asset = await self._portfolio.get_total_asset()
                    self._risk_manager.record_trade(
                        stock_code, current_price * holding.quantity, profit, exit_total_asset
                    )
                    self._exit_manager.clear(stock_code)
                return

        # 이미 보유 중인 종목은 신규 진입 평가 스킵 (청산만 위에서 처리)
        if holding:
            return

        # 2. 장 운영 시간 외 (09:30 이전 또는 15:20 이후) 신규 진입 차단
        if now_kst.hour < 9 or (now_kst.hour == 9 and now_kst.minute < 30):
            return  # 시초가 대기
        if now_kst.hour >= 15 and now_kst.minute >= 20:
            return  # 장마감 후

        # 3. AI 호출 쿨다운 체크 (종목당 60초)
        now_ts = time.monotonic()
        last_call = self._last_ai_call.get(stock_code, 0.0)
        if now_ts - last_call < AI_CALL_COOLDOWN_SEC:
            return

        # 4. 신규 진입 전략 평가
        recent_result = await self._db.execute(
            select(TradeModel)
            .where(TradeModel.stock_code == stock_code, TradeModel.status == "filled")
            .order_by(TradeModel.created_at.desc())
            .limit(5)
        )
        recent_trades_db = recent_result.scalars().all()
        recent_trades_list = [
            {
                "side": t.side,
                "price": t.price,
                "quantity": t.quantity,
                "time": t.created_at.isoformat() if t.created_at else "",
            }
            for t in recent_trades_db
        ]

        tick_data = {
            "volumes": cache["volumes"],
            "highs": cache["highs"],
            "lows": cache["lows"],
            "recent_trades": recent_trades_list,
            **data,
        }
        signal = await self._strategy.evaluate(stock_code, tick_data, cache["prices"])
        self._last_ai_call[stock_code] = time.monotonic()

        if not signal:
            return

        # AI 판단 결과 DB 저장
        ai_decision = AiDecision(
            stock_code=stock_code,
            decision=signal.action,
            confidence=signal.confidence,
            indicator_snapshot=signal.indicators if signal.indicators else {},
            prompt_text=json.dumps(signal.indicators, ensure_ascii=False, default=str)[:2000]
            if signal.indicators
            else "",
            response_text=signal.reason if signal.reason else "",
            provider=settings.ai_provider,
            model=settings.ai_model,
            token_usage_input=0,
            token_usage_output=0,
            cost_usd=0,
            decided_at=datetime.now(timezone.utc),
        )
        self._db.add(ai_decision)
        await self._db.commit()
        await self._db.refresh(ai_decision)
        logger.info("AI 판단 결과 저장", stock_code=stock_code, action=signal.action, confidence=signal.confidence)

        # 5. 리스크 검증 및 수량 계산
        total_asset = await self._portfolio.get_total_asset()
        if total_asset <= 0:
            total_asset = 10_000_000  # 보유 자산 없을 시 기본 1000만원 가정

        max_invest_per_trade = int(total_asset * self._risk_manager.max_position_ratio)
        quantity = max(1, max_invest_per_trade // current_price)
        order_amount = current_price * quantity

        current_holding_count = await self._portfolio.get_holdings_count()
        is_ok, reason = self._risk_manager.check_can_trade(
            stock_code, order_amount, total_asset, current_holding_count,
        )
        if not is_ok:
            logger.warning("리스크 한도로 거래 거부", stock_code=stock_code, reason=reason)
            return

        # 6. 주문 실행 (시장가 주문: price=0)
        try:
            stock_name = self._get_stock_name(stock_code)
            if signal.action == "buy":
                trade = await self._order_manager.execute_buy(
                    stock_code,
                    stock_name,
                    quantity,
                    0,
                    ai_decision_id=ai_decision.id,
                    estimated_price=current_price,
                )
                if trade.status == "filled":
                    await self._portfolio.update_after_buy(stock_code, stock_name, quantity, current_price)
                    self._risk_manager.record_trade(stock_code, order_amount, total_asset=total_asset)
                    if self._exit_manager:
                        self._exit_manager.record_entry(stock_code)
            elif signal.action == "sell":
                sell_quantity = holding.quantity if holding else quantity
                trade = await self._order_manager.execute_sell(
                    stock_code,
                    stock_name,
                    sell_quantity,
                    0,
                    ai_decision_id=ai_decision.id,
                    estimated_price=current_price,
                )
                if trade.status == "filled":
                    await self._portfolio.update_after_sell(stock_code, sell_quantity, current_price)
                    self._risk_manager.record_trade(stock_code, current_price * sell_quantity, total_asset=total_asset)
        except Exception as e:
            logger.error("주문 실행 중 오류", stock_code=stock_code, error=str(e))
            await self._db.rollback()
