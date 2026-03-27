"""Trading Engine 메인 루프"""

import asyncio
import json

import redis.asyncio as aioredis
import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.kis_client.auth import KisAuth
from app.kis_client.domestic_stock import KisDomesticStock
from app.kis_client.rest_client import KisRestClient
from app.trading_engine.ai_advisor.config import create_ai_advisor
from app.trading_engine.executor.order_manager import OrderManager
from app.trading_engine.executor.portfolio import PortfolioManager
from app.trading_engine.executor.risk_manager import RiskManager
from app.trading_engine.indicators.registry import create_default_registry
from app.trading_engine.strategies.default import DefaultStrategy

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

        # 모듈 초기화
        auth = KisAuth(redis_client=redis_client)
        rest_client = KisRestClient(auth)
        self._kis_stock = KisDomesticStock(rest_client)
        self._order_manager = OrderManager(self._kis_stock, db)
        self._portfolio = PortfolioManager(db)
        self._risk_manager = RiskManager()
        self._ai_advisor = create_ai_advisor()
        self._indicator_registry = create_default_registry()

        # 가격 히스토리 캐시 (종목코드 → 가격 리스트)
        self._price_cache: dict[str, list[float]] = {}

    async def start(self) -> None:
        """엔진 시작"""
        self._is_running = True
        logger.info("Trading Engine 시작")

        # Redis Streams 컨슈머 그룹 생성
        try:
            await self._redis.xgroup_create(STREAM_KEY, CONSUMER_GROUP, id="0", mkstream=True)
        except Exception:
            pass  # 이미 존재

        # 메인 루프
        while self._is_running:
            try:
                messages = await self._redis.xreadgroup(
                    CONSUMER_GROUP, CONSUMER_NAME,
                    {STREAM_KEY: ">"},
                    count=10, block=1000,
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
        """엔진 중지"""
        self._is_running = False

    async def _process_tick(self, data: dict) -> None:
        """틱 데이터 처리 → 매매 판단 → 주문 실행"""
        stock_code = data.get("stock_code", "")
        current_price = int(data.get("current_price", 0))
        if not stock_code or current_price <= 0:
            return

        # 가격 히스토리 업데이트
        if stock_code not in self._price_cache:
            self._price_cache[stock_code] = []
        self._price_cache[stock_code].insert(0, float(current_price))
        # 최근 200개만 유지
        self._price_cache[stock_code] = self._price_cache[stock_code][:200]

        price_history = self._price_cache[stock_code]

        # 매매 원칙 로드 (간소화: 빈 리스트)
        trading_rules: list[dict] = []

        # 전략 평가
        strategy = DefaultStrategy(self._indicator_registry, self._ai_advisor, trading_rules)
        signal = await strategy.evaluate(stock_code, data, price_history)

        if not signal:
            return

        # 리스크 검증
        total_asset = await self._portfolio.get_total_asset()
        order_amount = current_price * 1  # 기본 1주 (추후 수량 계산 로직 추가)
        is_ok, reason = self._risk_manager.check_can_trade(stock_code, order_amount, total_asset)
        if not is_ok:
            logger.warning("리스크 한도로 거래 거부", stock_code=stock_code, reason=reason)
            return

        # 주문 실행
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
