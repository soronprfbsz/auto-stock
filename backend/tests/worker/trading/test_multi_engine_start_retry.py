"""MultiStrategyEngine.start() 재시도 루프 테스트.

CapitalManager 초기화 실패(주로 재시작 직후 KIS inquire-balance 초당한도 EGW00215)
시, 과거엔 _run_cycle 이 그냥 return → start() 가 reload 아님 판정으로 break →
프로세스 종료 → docker 재시작 → 같은 rate-limit 재충돌(재시작 storm).
백오프 후 _retry_requested 로 사이클을 재실행해 프로세스를 살려 KIS 회복을 기다린다.
"""

from unittest.mock import AsyncMock

import pytest

from app.worker.trading.core.multi_engine import MultiStrategyEngine


@pytest.fixture
def engine():
    return MultiStrategyEngine(AsyncMock(), AsyncMock())


@pytest.mark.asyncio
async def test_start_exits_after_single_cycle_when_no_flag(engine):
    calls = []

    async def fake_cycle():
        calls.append(1)

    engine._run_cycle = fake_cycle
    await engine.start()
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_start_reloops_on_retry_then_exits(engine):
    # 일시적 실패 → _retry_requested=True → 재시도(프로세스 종료 X). 둘째 사이클은 플래그 없음 → 종료.
    calls = []

    async def fake_cycle():
        calls.append(1)
        if len(calls) == 1:
            engine._retry_requested = True

    engine._run_cycle = fake_cycle
    await engine.start()
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_start_reloops_on_reload_then_exits(engine):
    # 회귀 가드: reload 경로는 그대로 재로드 후, 플래그 없으면 종료.
    calls = []

    async def fake_cycle():
        calls.append(1)
        if len(calls) == 1:
            engine._reload_requested = True

    engine._run_cycle = fake_cycle
    await engine.start()
    assert len(calls) == 2
