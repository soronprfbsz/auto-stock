"""MultiStrategyEngine 시작 backstop reload publish 테스트.

race condition 방지: trading-engine 시작 직전에 strategy_config가 UPDATE되고
publish된 reload 시그널이 listener 미가동으로 유실되는 경우를 대비해,
첫 사이클 시작 N초 후 일회성 reload publish를 발사한다.
"""

import asyncio
from unittest.mock import AsyncMock

import pytest

from app.worker.trading.core.multi_engine import MultiStrategyEngine
from app.worker.trading.core.strategy_loader import RELOAD_CHANNEL


@pytest.fixture
def engine():
    db = AsyncMock()
    redis = AsyncMock()
    return MultiStrategyEngine(db, redis)


@pytest.mark.asyncio
async def test_startup_backstop_publishes_once(engine):
    await engine._startup_reload_backstop(delay=0)
    engine._redis.publish.assert_awaited_once_with(RELOAD_CHANNEL, "startup_backstop")
    assert engine._backstop_fired is True


@pytest.mark.asyncio
async def test_startup_backstop_skips_when_already_fired(engine):
    engine._backstop_fired = True
    await engine._startup_reload_backstop(delay=0)
    engine._redis.publish.assert_not_awaited()


@pytest.mark.asyncio
async def test_startup_backstop_skips_when_reload_already_requested(engine):
    engine._reload_requested = True
    await engine._startup_reload_backstop(delay=0)
    engine._redis.publish.assert_not_awaited()
    assert engine._backstop_fired is False


@pytest.mark.asyncio
async def test_startup_backstop_cancellable_during_sleep(engine):
    task = asyncio.create_task(engine._startup_reload_backstop(delay=10))
    await asyncio.sleep(0)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    engine._redis.publish.assert_not_awaited()
