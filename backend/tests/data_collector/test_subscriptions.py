"""SubscriptionManager 단위 테스트"""

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.data_collector.subscriptions import SubscriptionManager


@pytest.fixture
def manager():
    ws_client = MagicMock()
    ws_client.subscribe = AsyncMock(return_value=True)
    ws_client.unsubscribe = AsyncMock()
    db = AsyncMock()
    mgr = SubscriptionManager(ws_client, db)
    mgr._subscribed = {"005930", "000660", "035720"}
    return mgr


@pytest.mark.asyncio
async def test_replace_subscriptions_adds_new(manager):
    new_codes = {"005930", "000660", "035720", "051910"}
    await manager.replace_subscriptions(new_codes)
    assert "051910" in manager._subscribed


@pytest.mark.asyncio
async def test_replace_subscriptions_removes_old(manager):
    new_codes = {"005930", "000660"}
    await manager.replace_subscriptions(new_codes)
    assert "035720" not in manager._subscribed


@pytest.mark.asyncio
async def test_replace_subscriptions_respects_max(manager):
    manager._subscribed = set()
    # 50 codes, but max is 40
    new_codes = {f"00{i:04d}" for i in range(50)}
    await manager.replace_subscriptions(new_codes)
    assert len(manager._subscribed) <= 40


def test_subscribed_codes_returns_copy(manager):
    codes = manager.subscribed_codes
    assert codes == {"005930", "000660", "035720"}
    codes.add("test")
    assert "test" not in manager._subscribed
