"""DART API 클라이언트 공통 레이트리밋 + 서킷 브레이커.

2026-07-23 사고: 벌크 유니버스 스캔(3,924개 기업, concurrency=5, CFS→OFS
폴백 + 전년 재시도)이 수 초 내 수천 건을 발사해 DART가 서버 IP를 차단했고,
클라이언트는 차단된 엔드포인트에 실패 호출 1,316건을 계속 쏘아댔다.
KIS REST 클라이언트(app/external/kis/rest_client.py)는 rate limit이 있었지만
DART 클라이언트는 전무했던 것이 구조적 결함이었다.

이 모듈은 (1) 최소 호출 간격을 강제하고 (2) 연속 실패가 임계치를 넘으면
서킷을 열어 이후 acquire() 가 네트워크 호출 없이 즉시 실패하게 만든다.
DART 클라이언트에는 Redis 의존성이 없으므로, KIS 클라이언트와 달리
in-process 상태만 쓰는 단순한 in-memory 구현으로 충분하다(Redis 추가는 범위 밖).
"""

import asyncio
import time

import structlog

logger = structlog.get_logger()


class DartCircuitOpenError(Exception):
    """DART 서킷 브레이커가 열려 있어 호출을 차단했다."""


class DartRateLimiter:
    """DART API 호출 전역 레이트리밋 + 서킷 브레이커 (in-process)."""

    def __init__(
        self,
        rate_per_sec: float = 2.0,
        failure_threshold: int = 5,
        cooldown_sec: float = 300.0,
    ) -> None:
        self._min_interval = 1.0 / rate_per_sec
        self._failure_threshold = failure_threshold
        self._cooldown_sec = cooldown_sec

        self._lock = asyncio.Lock()
        self._last_request_time: float = 0.0
        self._consecutive_failures = 0
        self._circuit_open_at: float | None = None

    async def acquire(self) -> None:
        """호출 전 반드시 대기해야 한다. 서킷이 열려 있으면 즉시 예외를 던진다."""
        async with self._lock:
            if self._circuit_open_at is not None:
                elapsed_open = time.monotonic() - self._circuit_open_at
                if elapsed_open < self._cooldown_sec:
                    raise DartCircuitOpenError(f"DART 서킷 오픈 — 쿨다운 {self._cooldown_sec - elapsed_open:.1f}s 남음")
                # 쿨다운 경과 — half-open: 이번 1회 호출은 통과시키고 상태를 리셋한다.
                self._circuit_open_at = None
                self._consecutive_failures = 0

            now = time.monotonic()
            elapsed = now - self._last_request_time
            if elapsed < self._min_interval:
                await asyncio.sleep(self._min_interval - elapsed)
            self._last_request_time = time.monotonic()

    def record_success(self) -> None:
        self._consecutive_failures = 0
        self._circuit_open_at = None

    def record_failure(self) -> None:
        self._consecutive_failures += 1
        if self._consecutive_failures >= self._failure_threshold:
            self._circuit_open_at = time.monotonic()
            logger.warning(
                "DART 서킷 브레이커 오픈 — 연속 실패 임계치 도달",
                consecutive_failures=self._consecutive_failures,
                failure_threshold=self._failure_threshold,
                cooldown_sec=self._cooldown_sec,
            )


dart_limiter = DartRateLimiter()
