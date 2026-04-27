"""KOSPI/KOSDAQ 지수 등락률을 짧게 메모리 캐시하는 fetcher.

진입 시점 컨텍스트(`scan_detail.context.session`)를 채우는 데 사용한다.
`KisDomesticStockClient.get_index_change_rate`는 매 호출마다 KIS REST를 때리므로
같은 스캔 사이클에서 후보 N건이 모두 한 번씩 호출하면 부하가 N배가 된다.
TTL 기본 5분으로 한 사이클당 1회만 실호출되도록 한다.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable, Protocol

import structlog

logger = structlog.get_logger()


class _IndexClient(Protocol):
    async def get_index_change_rate(self, index_code: str = "0001") -> float: ...


@dataclass(frozen=True)
class IndexSession:
    kospi_change_pct: float | None
    kosdaq_change_pct: float | None


class IndexSessionProvider:
    def __init__(
        self,
        client: _IndexClient,
        ttl: timedelta = timedelta(minutes=5),
        *,
        now_fn: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        self._client = client
        self._ttl = ttl
        self._now_fn = now_fn
        self._cached: IndexSession | None = None
        self._cached_at: datetime | None = None

    async def fetch(self) -> IndexSession:
        """캐시 TTL 내 즉시 반환, 만료 시 KIS API 2회 호출 후 캐싱.

        **Fail-safe 계약 (P0 요구사항):** KIS API 호출이 실패해도 예외를 전파하지 않는다.
        실패 시 `IndexSession(kospi_change_pct=None, kosdaq_change_pct=None)`을 반환하고
        경고 로그를 남긴다. 로깅 의존성의 실패가 스캔/진입 파이프라인을 블로킹해선 안 된다.

        동시 호출 안전성 없음 — 캐시 미스 상태에서 여러 코루틴이 동시에 진입하면
        KIS API가 중복 호출된다(thundering herd). 현재 설계는 스캔 사이클당 1회
        순차 호출을 가정한다. 호출 패턴이 바뀔 경우 asyncio.Lock을 추가할 것.
        """
        now = self._now_fn()
        if self._cached and self._cached_at and (now - self._cached_at) < self._ttl:
            return self._cached
        try:
            kospi = await self._client.get_index_change_rate("0001")
            kosdaq = await self._client.get_index_change_rate("1001")
            self._cached = IndexSession(kospi_change_pct=kospi, kosdaq_change_pct=kosdaq)
            self._cached_at = now
        except Exception as e:
            logger.warning(
                "KIS 지수 API 호출 실패 — IndexSession은 None으로 채워짐",
                error=str(e),
            )
            self._cached = IndexSession(kospi_change_pct=None, kosdaq_change_pct=None)
            self._cached_at = now
        return self._cached
