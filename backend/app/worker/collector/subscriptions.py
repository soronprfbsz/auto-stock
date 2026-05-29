"""WebSocket 구독 관리 — internal(screener) + external(holdings/daytrading) 분리 추적.

screener 결과는 internal 집합으로 매 사이클 통째 교체되지만, holdings/daytrading 등
외부 요청은 external 집합으로 별도 관리되어 internal 교체에 영향받지 않는다.
KIS 구독/해제는 두 집합의 합집합 boundary 에서만 일어난다(같은 코드가 양쪽에 있으면
한 번만 KIS 구독, 양쪽 모두에서 빠질 때만 KIS 해제).
"""

import structlog

from app.external.kis.constants import MAX_WS_SUBSCRIPTIONS
from app.external.kis.ws_client import KisWebSocketClient

logger = structlog.get_logger().bind(strategy="collector")


class SubscriptionManager:
    """KIS WebSocket 구독 상태 관리.

    - `replace_internal(codes)`: screener 결과로 internal 집합을 통째 교체.
      external 에 있는 코드는 KIS unsubscribe/subscribe 호출 생략(중복 방지).
    - `add_external(code)`: 외부 명시 구독. MAX 도달 시 LRU external → internal 순으로 evict.
    - `remove_external(code)`: 외부 구독 제거. internal 에도 없으면 KIS unsubscribe.
    """

    def __init__(self, ws_client: KisWebSocketClient) -> None:
        self._ws = ws_client
        self._internal: set[str] = set()
        # insertion 순서 유지(LRU evict용). value 는 placeholder.
        self._external: dict[str, bool] = {}

    @property
    def subscribed_codes(self) -> set[str]:
        return self._internal | self._external.keys()

    @property
    def subscribed_count(self) -> int:
        return len(self._internal | self._external.keys())

    @property
    def external_codes(self) -> set[str]:
        return set(self._external.keys())

    @property
    def internal_codes(self) -> set[str]:
        return set(self._internal)

    async def replace_internal(self, new_internal: set[str]) -> None:
        """screener 결과로 internal 집합 교체. external 코드는 그대로 보존."""
        external_codes = set(self._external.keys())

        # MAX 안에서 합집합이 들어가도록 internal-only 비중복분만 트림(external 우선).
        exclusive = new_internal - external_codes
        budget = max(0, MAX_WS_SUBSCRIPTIONS - len(external_codes))
        if len(exclusive) > budget:
            exclusive = set(sorted(exclusive)[:budget])
        new_internal = exclusive | (new_internal & external_codes)

        # 1. KIS unsubscribe: internal 에서 빠지고 external 에도 없는 코드만.
        to_remove = (self._internal - new_internal) - external_codes
        for code in to_remove:
            await self._ws.unsubscribe(code)
            logger.info("종목 구독 해제", stock_code=code, owner="internal")

        # 2. KIS subscribe: internal 에 새로 추가되고 external 에도 없는 코드만.
        to_add = (new_internal - self._internal) - external_codes
        added: set[str] = set()
        for code in to_add:
            is_ok = await self._ws.subscribe(code)
            if is_ok:
                added.add(code)
                logger.info("종목 구독 추가", stock_code=code, owner="internal")

        # 실제 살아남는 internal: (기존에 살아있던 코드) ∪ (external 와 겹치는 코드) ∪ (이번에 KIS 구독 성공한 코드).
        self._internal = (new_internal & self._internal) | (new_internal & external_codes) | added

    async def add_external(self, code: str) -> bool:
        """외부 명시 구독 등록. 이미 등록돼 있으면 LRU 갱신만 하고 True.

        MAX 도달 시 가장 오래된 external 우선, 없으면 임의 internal 코드 1건 evict.
        KIS subscribe 성공한 경우에만 external 에 기록.
        """
        if code in self._external:
            # 이미 external 에 있으면 dict 끝으로 이동(LRU 갱신).
            self._external.pop(code)
            self._external[code] = True
            return True

        if code in self._internal:
            # internal 에만 있으면 external 로 승격(KIS 호출 없이) — 이후 internal 교체에도 보존.
            self._external[code] = True
            return True

        if self.subscribed_count >= MAX_WS_SUBSCRIPTIONS:
            evicted = await self._evict_one()
            if not evicted:
                logger.warning("외부 구독 추가 실패: evict 불가", stock_code=code)
                return False

        is_ok = await self._ws.subscribe(code)
        if is_ok:
            self._external[code] = True
            logger.info("종목 구독 추가", stock_code=code, owner="external")
        return is_ok

    async def remove_external(self, code: str) -> None:
        """외부 구독 제거. internal 에도 없으면 KIS unsubscribe."""
        if code not in self._external:
            return
        del self._external[code]
        if code not in self._internal:
            await self._ws.unsubscribe(code)
            logger.info("종목 구독 해제", stock_code=code, owner="external")

    async def _evict_one(self) -> str | None:
        """MAX 도달 시 1건 evict. external LRU(가장 오래된) → internal 임의 순."""
        if self._external:
            oldest = next(iter(self._external))
            del self._external[oldest]
            if oldest not in self._internal:
                await self._ws.unsubscribe(oldest)
            logger.info("최대 구독 수 도달, 구독 해제", stock_code=oldest, owner="external")
            return oldest
        if self._internal:
            victim = next(iter(self._internal))
            self._internal.discard(victim)
            await self._ws.unsubscribe(victim)
            logger.info("최대 구독 수 도달, 구독 해제", stock_code=victim, owner="internal")
            return victim
        return None
