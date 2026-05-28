"""StrategyLoader.watch_reload 복원력 테스트.

핫리로드 좀비화 회귀 방지: pubsub 수신 루프가 ConnectionError 등으로
끊겨도 죽지 않고 재구독해야 하며(half-open 자가복구), 실제 reload 신호나
cancel에만 종료해야 한다.
"""

import asyncio
from unittest.mock import AsyncMock

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from app.worker.trading.core.strategy_loader import RELOAD_CHANNEL, StrategyLoader


class _FakePubSub:
    """get_message 호출 시 미리 짜둔 스크립트대로 동작하는 fake pubsub."""

    def __init__(self, script):
        # script 항목: ("raise", exc) | ("message", data) | ("none",)
        self._script = list(script)
        self.subscribed = []
        self.unsubscribed = []
        self.closed = False

    async def subscribe(self, channel):
        self.subscribed.append(channel)

    async def unsubscribe(self, channel):
        self.unsubscribed.append(channel)

    async def get_message(self, ignore_subscribe_messages=True, timeout=None):
        if not self._script:
            # 스크립트 소진 후엔 idle(메시지 없음)을 흉내낸다.
            await asyncio.sleep(0)
            return None
        action = self._script.pop(0)
        if action[0] == "raise":
            raise action[1]
        if action[0] == "message":
            return {"type": "message", "data": action[1]}
        return None

    async def aclose(self):
        self.closed = True


class _FakeRedis:
    """pubsub() 호출마다 미리 준비된 _FakePubSub를 순서대로 반환."""

    def __init__(self, pubsubs):
        self._pubsubs = list(pubsubs)
        self.created = []

    def pubsub(self):
        ps = self._pubsubs.pop(0)
        self.created.append(ps)
        return ps


@pytest.fixture(autouse=True)
def _fast_backoff(monkeypatch):
    # 재구독 백오프를 0으로 낮춰 테스트 지연 제거
    monkeypatch.setattr(StrategyLoader, "_RELOAD_BACKOFF_MIN_SEC", 0.0)
    monkeypatch.setattr(StrategyLoader, "_RELOAD_BACKOFF_MAX_SEC", 0.0)


@pytest.mark.asyncio
async def test_returns_on_reload_message():
    ps = _FakePubSub([("message", "config_changed:x")])
    redis = _FakeRedis([ps])
    loader = StrategyLoader(AsyncMock(), redis)

    await asyncio.wait_for(loader.watch_reload(), timeout=2)

    assert loader.reload_requested is True
    assert ps.subscribed == [RELOAD_CHANNEL]
    assert ps.closed is True


@pytest.mark.asyncio
async def test_reconnects_after_connection_error():
    # 1차 구독: get_message가 ConnectionError → 재구독해야 함
    # 2차 구독: 실제 reload 신호 수신
    broken = _FakePubSub([("raise", RedisConnectionError("half-open"))])
    healthy = _FakePubSub([("message", "config_changed:y")])
    redis = _FakeRedis([broken, healthy])
    loader = StrategyLoader(AsyncMock(), redis)

    await asyncio.wait_for(loader.watch_reload(), timeout=2)

    assert loader.reload_requested is True
    assert len(redis.created) == 2  # 재구독 발생
    assert broken.closed is True
    assert healthy.closed is True


@pytest.mark.asyncio
async def test_ignores_none_messages_until_reload():
    ps = _FakePubSub([("none",), ("none",), ("message", "reset_defaults")])
    redis = _FakeRedis([ps])
    loader = StrategyLoader(AsyncMock(), redis)

    await asyncio.wait_for(loader.watch_reload(), timeout=2)

    assert loader.reload_requested is True


@pytest.mark.asyncio
async def test_cancellable_while_idle():
    # 메시지 없이 idle 상태에서 cancel → 깔끔히 종료(CancelledError 흡수)
    idle = _FakePubSub([])  # 항상 None 반환
    redis = _FakeRedis([idle])
    loader = StrategyLoader(AsyncMock(), redis)

    task = asyncio.create_task(loader.watch_reload())
    await asyncio.sleep(0.05)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)

    assert loader.reload_requested is False
    assert idle.closed is True
