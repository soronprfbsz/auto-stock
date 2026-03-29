"""Trading Engine 메인 루프"""

import asyncio

import redis.asyncio as aioredis
import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.kis_client.auth import KisAuth
from app.kis_client.domestic_stock import KisDomesticStock
from app.kis_client.rest_client import KisRestClient
from app.setting.repository import SettingRepository
from app.trading_engine.ai_advisor.config import create_ai_advisor
from app.trading_engine.executor.order_manager import OrderManager
from app.trading_engine.executor.portfolio import PortfolioManager
from app.trading_engine.executor.risk_manager import RiskManager
from app.trading_engine.exit_manager import ExitManager
from app.trading_engine.indicators.atr import AtrIndicator
from app.trading_engine.strategies.registry import create_strategy

logger = structlog.get_logger()

STREAM_KEY = "stream:market:tick"
CONSUMER_GROUP = "trading-engine"
CONSUMER_NAME = "engine-1"


class TradingEngine:
    """매매 판단 + 주문 실행 엔진"""

    def __init__(self, db: AsyncSession, redis_client: aioredis.Redis) -> None:
        self._db = db
        self._redis = redis_client
        self._is_running = False

        # KIS 클라이언트
        auth = KisAuth(redis_client=redis_client)
        rest_client = KisRestClient(auth)
        self._kis_stock = KisDomesticStock(rest_client)
        self._order_manager = OrderManager(self._kis_stock, db)
        self._portfolio = PortfolioManager(db)

        # AI
        self._ai_advisor = create_ai_advisor()

        # 설정 기반 모듈 (start에서 로드)
        self._strategy = None
        self._risk_manager = None
        self._exit_manager = None

        # 캐시: 종목코드 → {prices, volumes, highs, lows}
        self._tick_cache: dict[str, dict[str, list]] = {}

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
            from app.trading_engine.indicators.registry import create_default_registry
            from app.trading_engine.strategies.default import DefaultStrategy

            registry = create_default_registry()
            self._strategy = DefaultStrategy(registry, self._ai_advisor, [])
            self._exit_manager = ExitManager()
            logger.info("기본 전략 사용 (DB 설정 없음)")

        # 리스크 설정
        risk_cfg = await repo.find_active_strategy_config("risk")
        risk_config = risk_cfg.config if risk_cfg else {}
        self._risk_manager = RiskManager(risk_config)

    async def _load_trading_rules(self, repo: SettingRepository) -> list[dict]:
        rules = await repo.find_active_rules()
        return [{"name": r.name, "type": r.rule_type, "config": r.rule_config} for r in rules]

    async def start(self) -> None:
        """엔진 시작"""
        self._is_running = True
        logger.info("Trading Engine 시작")

        await self._load_config()

        try:
            await self._redis.xgroup_create(STREAM_KEY, CONSUMER_GROUP, id="0", mkstream=True)
        except Exception:
            pass

        while self._is_running:
            try:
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
        volume = int(data.get("volume", 0))
        high_price = float(data.get("high_price", current_price))
        low_price = float(data.get("low_price", current_price))

        if not stock_code or current_price <= 0:
            return

        # 틱 캐시 업데이트
        if stock_code not in self._tick_cache:
            self._tick_cache[stock_code] = {"prices": [], "volumes": [], "highs": [], "lows": []}
        cache = self._tick_cache[stock_code]
        cache["prices"].insert(0, float(current_price))
        cache["volumes"].insert(0, volume)
        cache["highs"].insert(0, high_price)
        cache["lows"].insert(0, low_price)
        for key in cache:
            cache[key] = cache[key][:200]

        # 1. 보유 종목 청산 체크 (AI 호출 없이 즉시)
        holding = await self._portfolio.get_holding(stock_code)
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
                stock_name = data.get("stock_name", stock_code)
                trade = await self._order_manager.execute_sell(
                    stock_code,
                    stock_name,
                    holding.quantity,
                    current_price,
                )
                if trade.status == "filled":
                    await self._portfolio.update_after_sell(stock_code, holding.quantity, current_price)
                    profit = (current_price - holding.average_buy_price) * holding.quantity
                    self._risk_manager.record_trade(stock_code, current_price * holding.quantity, profit)
                    self._exit_manager.clear(stock_code)
                return

        # 2. 신규 진입 전략 평가
        tick_data = {
            "volumes": cache["volumes"],
            "highs": cache["highs"],
            "lows": cache["lows"],
            **data,
        }
        signal = await self._strategy.evaluate(stock_code, tick_data, cache["prices"])

        if not signal:
            return

        # 3. 리스크 검증
        total_asset = await self._portfolio.get_total_asset()
        order_amount = current_price * 1
        is_ok, reason = self._risk_manager.check_can_trade(stock_code, order_amount, total_asset)
        if not is_ok:
            logger.warning("리스크 한도로 거래 거부", stock_code=stock_code, reason=reason)
            return

        # 4. 주문 실행
        stock_name = data.get("stock_name", stock_code)
        if signal.action == "buy":
            trade = await self._order_manager.execute_buy(stock_code, stock_name, 1, current_price)
            if trade.status == "filled":
                await self._portfolio.update_after_buy(stock_code, stock_name, 1, current_price)
                self._risk_manager.record_trade(stock_code, order_amount)
        elif signal.action == "sell":
            trade = await self._order_manager.execute_sell(stock_code, stock_name, 1, current_price)
            if trade.status == "filled":
                await self._portfolio.update_after_sell(stock_code, 1, current_price)
                self._risk_manager.record_trade(stock_code, order_amount)
