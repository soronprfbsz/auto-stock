"""SubscriptionManager 단위 테스트.

internal(screener) 과 external(holdings/daytrading) 의 분리, 그리고
replace_internal 이 external 구독을 침범하지 않는다는 핵심 불변식을 검증한다.
"""

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.worker.collector.subscriptions import SubscriptionManager


@pytest.fixture
def manager() -> SubscriptionManager:
    ws_client = MagicMock()
    ws_client.subscribe = AsyncMock(return_value=True)
    ws_client.unsubscribe = AsyncMock()
    return SubscriptionManager(ws_client)


@pytest.mark.asyncio
async def test_replace_internal_adds_new(manager: SubscriptionManager) -> None:
    await manager.replace_internal({"005930", "000660", "035720"})
    await manager.replace_internal({"005930", "000660", "035720", "051910"})
    assert "051910" in manager.subscribed_codes
    assert manager._ws.subscribe.await_count == 4


@pytest.mark.asyncio
async def test_replace_internal_removes_dropped(manager: SubscriptionManager) -> None:
    await manager.replace_internal({"005930", "000660", "035720"})
    await manager.replace_internal({"005930", "000660"})
    assert "035720" not in manager.subscribed_codes
    manager._ws.unsubscribe.assert_awaited_once_with("035720")


@pytest.mark.asyncio
async def test_replace_internal_respects_max(manager: SubscriptionManager) -> None:
    new_codes = {f"00{i:04d}" for i in range(50)}
    await manager.replace_internal(new_codes)
    assert manager.subscribed_count <= 40


@pytest.mark.asyncio
async def test_external_survives_replace_internal(manager: SubscriptionManager) -> None:
    """핵심 회귀 가드: holdings/daytrading 가 등록한 external 구독은
    screener 가 빈 결과를 replace_internal 로 밀어도 절대 KIS unsubscribe 되지 않아야 한다.
    이게 깨지면 보유종목 실시간 가격이 30초 REST 폴링으로 회귀한다.
    """
    await manager.add_external("005930")
    await manager.add_external("000660")
    manager._ws.subscribe.reset_mock()
    manager._ws.unsubscribe.reset_mock()

    await manager.replace_internal(set())

    manager._ws.unsubscribe.assert_not_called()
    assert {"005930", "000660"} <= manager.subscribed_codes


@pytest.mark.asyncio
async def test_add_external_skips_when_already_subscribed(manager: SubscriptionManager) -> None:
    await manager.add_external("005930")
    manager._ws.subscribe.reset_mock()
    ok = await manager.add_external("005930")
    assert ok
    manager._ws.subscribe.assert_not_called()


@pytest.mark.asyncio
async def test_add_external_promotes_internal_without_kis_call(
    manager: SubscriptionManager,
) -> None:
    """internal 에만 있던 코드를 add_external 하면 KIS 호출 없이 external 승격되어야 한다.
    이후 replace_internal(set()) 에도 살아남는다.
    """
    await manager.replace_internal({"005930"})
    manager._ws.subscribe.reset_mock()
    manager._ws.unsubscribe.reset_mock()

    ok = await manager.add_external("005930")
    assert ok
    manager._ws.subscribe.assert_not_called()

    await manager.replace_internal(set())
    manager._ws.unsubscribe.assert_not_called()
    assert "005930" in manager.subscribed_codes


@pytest.mark.asyncio
async def test_internal_and_external_overlap_single_kis_subscribe(
    manager: SubscriptionManager,
) -> None:
    """external 에 이미 있는 코드는 internal 에 추가돼도 KIS 중복 subscribe 호출 금지."""
    await manager.add_external("005930")
    manager._ws.subscribe.reset_mock()
    await manager.replace_internal({"005930", "000660"})
    # 000660 만 새로 KIS subscribe, 005930 은 생략.
    manager._ws.subscribe.assert_awaited_once_with("000660")


@pytest.mark.asyncio
async def test_remove_external_unsubscribes_when_not_internal(
    manager: SubscriptionManager,
) -> None:
    await manager.add_external("005930")
    await manager.remove_external("005930")
    manager._ws.unsubscribe.assert_awaited_once_with("005930")
    assert "005930" not in manager.subscribed_codes


@pytest.mark.asyncio
async def test_remove_external_keeps_kis_when_internal_has_it(
    manager: SubscriptionManager,
) -> None:
    await manager.replace_internal({"005930"})
    await manager.add_external("005930")
    manager._ws.unsubscribe.reset_mock()

    await manager.remove_external("005930")
    manager._ws.unsubscribe.assert_not_called()
    assert "005930" in manager.subscribed_codes


@pytest.mark.asyncio
async def test_subscribed_codes_returns_union(manager: SubscriptionManager) -> None:
    await manager.replace_internal({"005930"})
    await manager.add_external("000660")
    assert manager.subscribed_codes == {"005930", "000660"}
    assert manager.subscribed_count == 2
