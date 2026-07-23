"""DART 레이트리밋 + 서킷 브레이커 테스트. 전부 오프라인(네트워크 호출 없음)."""

import asyncio
import time

import pytest

from app.external.dart.rate_limit import DartCircuitOpenError, DartRateLimiter


@pytest.mark.asyncio
async def test_acquire_enforces_minimum_interval():
    limiter = DartRateLimiter(rate_per_sec=100.0)  # min_interval = 0.01s

    await limiter.acquire()
    start = time.monotonic()
    await limiter.acquire()
    elapsed = time.monotonic() - start

    assert elapsed >= 0.01


@pytest.mark.asyncio
async def test_circuit_opens_after_failure_threshold_and_blocks_before_any_network_call():
    limiter = DartRateLimiter(rate_per_sec=1000.0, failure_threshold=3, cooldown_sec=60.0)
    for _ in range(3):
        limiter.record_failure()

    network_called = False

    async def call_with_limiter() -> None:
        nonlocal network_called
        await limiter.acquire()  # 서킷 오픈 상태라 여기서 raise 되어야 함
        network_called = True  # 도달하면 안 됨(네트워크 호출 시뮬레이션)

    with pytest.raises(DartCircuitOpenError):
        await call_with_limiter()

    assert network_called is False


@pytest.mark.asyncio
async def test_record_success_resets_failure_count_and_keeps_circuit_closed():
    limiter = DartRateLimiter(rate_per_sec=1000.0, failure_threshold=3, cooldown_sec=60.0)
    limiter.record_failure()
    limiter.record_failure()
    limiter.record_success()  # 연속 실패 카운트 리셋
    limiter.record_failure()
    limiter.record_failure()
    # 리셋 이후 2회뿐이라 threshold(3) 미달 — 서킷이 열리면 안 된다.
    await limiter.acquire()  # raise 되면 실패


@pytest.mark.asyncio
async def test_circuit_half_opens_after_cooldown_elapses():
    limiter = DartRateLimiter(rate_per_sec=1000.0, failure_threshold=1, cooldown_sec=0.05)
    limiter.record_failure()

    with pytest.raises(DartCircuitOpenError):
        await limiter.acquire()

    await asyncio.sleep(0.06)
    await limiter.acquire()  # 쿨다운 경과 — half-open 으로 시험 호출 허용
