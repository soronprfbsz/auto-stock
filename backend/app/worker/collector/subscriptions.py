"""WebSocket 구독 관리 (스크리너 결과 기반, 최대 40종목)"""

import structlog

from app.external.kis.constants import MAX_WS_SUBSCRIPTIONS
from app.external.kis.ws_client import KisWebSocketClient

logger = structlog.get_logger().bind(strategy="collector")


class SubscriptionManager:
    """WebSocket 구독 관리 (스크리너 전용)"""

    def __init__(self, ws_client: KisWebSocketClient) -> None:
        self._ws = ws_client
        self._subscribed: set[str] = set()

    async def replace_subscriptions(self, new_codes: set[str]) -> None:
        """스크리너 결과로 구독 종목 교체 (최대 40종목)"""
        new_codes = set(list(new_codes)[:MAX_WS_SUBSCRIPTIONS])
        to_remove = self._subscribed - new_codes
        for code in to_remove:
            await self._ws.unsubscribe(code)
            self._subscribed.discard(code)
            logger.info("종목 구독 해제", stock_code=code)
        to_add = new_codes - self._subscribed
        for code in to_add:
            if len(self._subscribed) >= MAX_WS_SUBSCRIPTIONS:
                break
            is_ok = await self._ws.subscribe(code)
            if is_ok:
                self._subscribed.add(code)
                logger.info("종목 구독 추가", stock_code=code)

    @property
    def subscribed_codes(self) -> set[str]:
        return set(self._subscribed)

    @property
    def subscribed_count(self) -> int:
        return len(self._subscribed)
