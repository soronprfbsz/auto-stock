"""감시 종목 구독 관리 (동적 추가/삭제, 최대 40종목)"""

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.external.kis.constants import MAX_WS_SUBSCRIPTIONS
from app.external.kis.ws_client import KisWebSocketClient
from app.api.stock.model import WatchedStock

logger = structlog.get_logger()


class SubscriptionManager:
    """감시 종목 WebSocket 구독 관리"""

    def __init__(self, ws_client: KisWebSocketClient, db: AsyncSession) -> None:
        self._ws = ws_client
        self._db = db
        self._subscribed: set[str] = set()

    async def sync_from_db(self) -> None:
        """DB의 활성 감시 종목과 WebSocket 구독을 동기화"""
        result = await self._db.execute(select(WatchedStock).where(WatchedStock.is_active))
        active_stocks = {s.stock_code for s in result.scalars().all()}

        # 삭제된 종목 구독 해제
        to_remove = self._subscribed - active_stocks
        for code in to_remove:
            await self._ws.unsubscribe(code)
            self._subscribed.discard(code)
            logger.info("종목 구독 해제", stock_code=code)

        # 새 종목 구독
        to_add = active_stocks - self._subscribed
        for code in to_add:
            if len(self._subscribed) >= MAX_WS_SUBSCRIPTIONS:
                logger.warning("최대 구독 수 도달, 추가 구독 중단", max=MAX_WS_SUBSCRIPTIONS)
                break
            is_ok = await self._ws.subscribe(code)
            if is_ok:
                self._subscribed.add(code)
                logger.info("종목 구독 추가", stock_code=code)

    async def replace_subscriptions(self, new_codes: set[str]) -> None:
        """스크리너 결과로 구독 종목 교체 (최대 40종목)"""
        new_codes = set(list(new_codes)[:MAX_WS_SUBSCRIPTIONS])
        to_remove = self._subscribed - new_codes
        for code in to_remove:
            await self._ws.unsubscribe(code)
            self._subscribed.discard(code)
            logger.info("스크리너: 종목 구독 해제", stock_code=code)
        to_add = new_codes - self._subscribed
        for code in to_add:
            if len(self._subscribed) >= MAX_WS_SUBSCRIPTIONS:
                break
            is_ok = await self._ws.subscribe(code)
            if is_ok:
                self._subscribed.add(code)
                logger.info("스크리너: 종목 구독 추가", stock_code=code)

    @property
    def subscribed_codes(self) -> set[str]:
        return set(self._subscribed)

    @property
    def subscribed_count(self) -> int:
        return len(self._subscribed)
