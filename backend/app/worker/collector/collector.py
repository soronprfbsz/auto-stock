"""실시간 시세 수집기 (WebSocket → Redis Streams + PostgreSQL 벌크 저장)"""

import asyncio
from datetime import datetime, timezone

import redis.asyncio as aioredis
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.worker.collector.handlers import MessageHandler
from app.worker.collector.subscriptions import SubscriptionManager
from app.external.kis.auth import KisAuth, get_trading_mode
from app.external.kis.constants import (
    MARKET_CLOSE_HOUR,
    MARKET_CLOSE_MINUTE,
    PRE_MARKET_HOUR,
    PRE_MARKET_MINUTE,
)
from app.external.kis.ws_client import KisWebSocketClient
from app.api.screener.screener import StockScreener
from app.api.stock.model import PriceHistory

logger = structlog.get_logger()

# DB 벌크 저장 주기 (초)
BULK_SAVE_INTERVAL_SEC = 30
# 구독 동기화 주기 (초) — 스크리너 폴링 주기와 동일
SYNC_INTERVAL_SEC = 120


class DataCollector:
    """실시간 시세 수집 프로세스"""

    def __init__(self, db: AsyncSession, redis_client: aioredis.Redis) -> None:
        self._db = db
        self._redis = redis_client
        self._is_running = False
        self._ws_client: KisWebSocketClient | None = None
        self._handler = MessageHandler(redis_client)
        self._sub_manager: SubscriptionManager | None = None
        self._screener: StockScreener | None = None

    def set_screener(self, screener: StockScreener) -> None:
        self._screener = screener

    async def start(self) -> None:
        """수집기 시작"""
        self._is_running = True

        # 현재 거래 모드에 맞는 KIS WebSocket 연결
        mode = await get_trading_mode(self._redis)
        auth = KisAuth(redis_client=self._redis, mode=mode)
        self._ws_client = KisWebSocketClient(auth)
        self._sub_manager = SubscriptionManager(self._ws_client, self._db)
        logger.info("Data Collector 시작", mode=mode)

        # DB에서 감시 종목 로드 및 구독
        await self._sub_manager.sync_from_db()

        # 병렬 태스크: WebSocket 수신 + 벌크 저장 + 구독 동기화
        await asyncio.gather(
            self._ws_receive_loop(),
            self._bulk_save_loop(),
            self._sync_subscription_loop(),
        )

    async def stop(self) -> None:
        self._is_running = False

    async def _ws_receive_loop(self) -> None:
        """WebSocket 메시지 수신 루프"""
        while self._is_running:
            if not self._is_market_hours():
                logger.info("장외 시간, 대기 중...")
                await asyncio.sleep(60)
                continue

            try:
                await self._ws_client.connect(self._handler.handle)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("WebSocket 수신 오류", error=str(e))
                await asyncio.sleep(5)

    async def _bulk_save_loop(self) -> None:
        """DB 벌크 저장 루프 (30초 주기)"""
        while self._is_running:
            await asyncio.sleep(BULK_SAVE_INTERVAL_SEC)
            buffer = self._handler.get_and_clear_buffer()
            if not buffer:
                continue

            try:
                for item in buffer:
                    self._db.add(
                        PriceHistory(
                            stock_code=item["stock_code"],
                            price=item["price"],
                            volume=item["volume"],
                            recorded_at=datetime.fromisoformat(item["recorded_at"]),
                        )
                    )
                await self._db.commit()
                logger.info("시세 벌크 저장 완료", count=len(buffer))
            except Exception as e:
                logger.error("시세 벌크 저장 실패", error=str(e))
                await self._db.rollback()

    async def _sync_subscription_loop(self) -> None:
        """구독 동기화 루프 (60초 주기)"""
        while self._is_running:
            await asyncio.sleep(SYNC_INTERVAL_SEC)
            try:
                if self._screener and self._is_market_hours():
                    candidates = await self._screener.screen_once()
                    if candidates:
                        new_codes = {c.stock_code for c in candidates}
                        await self._sub_manager.replace_subscriptions(new_codes)
                        # 스크리너 결과를 watched_stock에 자동 등록 (종목명 보존용)
                        await self._upsert_watched_stocks(candidates)
                else:
                    await self._sub_manager.sync_from_db()
            except Exception as e:
                logger.error("구독 동기화 실패", error=str(e))

    async def _upsert_watched_stocks(self, candidates: list) -> None:
        """스크리너 결과를 watched_stock에 등록 (이미 있으면 스킵)"""
        from app.api.stock.model import WatchedStock

        for c in candidates:
            existing = (await self._db.execute(
                select(WatchedStock).where(WatchedStock.stock_code == c.stock_code)
            )).scalar_one_or_none()
            if not existing:
                self._db.add(WatchedStock(
                    stock_code=c.stock_code,
                    stock_name=c.stock_name,
                    market="kospi",
                    is_active=True,
                ))
        try:
            await self._db.commit()
        except Exception:
            await self._db.rollback()

    def _is_market_hours(self) -> bool:
        """현재 장 운영시간인지 확인 (KST 기준)"""
        from datetime import timedelta

        now_kst = datetime.now(timezone.utc) + timedelta(hours=9)
        hour, minute = now_kst.hour, now_kst.minute
        t = hour * 60 + minute
        pre_open = PRE_MARKET_HOUR * 60 + PRE_MARKET_MINUTE
        close = MARKET_CLOSE_HOUR * 60 + MARKET_CLOSE_MINUTE + 30  # 시간외 30분 포함
        return pre_open <= t <= close
