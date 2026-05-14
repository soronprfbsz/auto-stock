"""BaseOrderExecutor 의 동시호가 구간 체결 확인 폴링 분기 테스트.

장 마감 동시호가(15:20~15:30) 매수는 15:30:00에 단일가로 일괄 체결되므로 그 전엔
KIS 체결내역에 잡히지 않는다. 5회 폴링(약 4.5초)은 의미가 없고 false-unconfirmed 만
유발한다 — 따라서 해당 구간에서는 폴링 자체를 생략하고 즉시 unconfirmed 로 리턴해야 한다.
"""

from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.common.market.timezone import KST
from app.worker.trading.executor.base_executor import BaseOrderExecutor


@pytest.mark.asyncio
async def test_skips_polling_during_closing_auction():
    kis = AsyncMock()
    kis.get_executions = AsyncMock()
    executor = BaseOrderExecutor(kis, db=MagicMock())

    auction_now = datetime(2026, 5, 14, 15, 25, 30, tzinfo=KST)
    with patch(
        "app.worker.trading.executor.base_executor.now_kst",
        return_value=auction_now,
    ):
        price, qty, _executed_at, confirmed = await executor._resolve_execution_fill(
            order_no="0043418900",
            fallback_price=15310,
            fallback_quantity=9,
        )

    assert confirmed is False
    assert price == 15310
    assert qty == 9
    kis.get_executions.assert_not_called()


@pytest.mark.asyncio
async def test_polls_outside_closing_auction():
    kis = AsyncMock()
    kis.get_executions = AsyncMock(return_value=[])
    executor = BaseOrderExecutor(kis, db=MagicMock())

    intraday_now = datetime(2026, 5, 14, 11, 0, 0, tzinfo=KST)
    with (
        patch(
            "app.worker.trading.executor.base_executor.now_kst",
            return_value=intraday_now,
        ),
        patch(
            "app.worker.trading.executor.base_executor.asyncio.sleep",
            new=AsyncMock(),
        ),
    ):
        _price, _qty, _executed_at, confirmed = await executor._resolve_execution_fill(
            order_no="0043418900",
            fallback_price=15310,
            fallback_quantity=9,
        )

    assert confirmed is False
    assert kis.get_executions.call_count == 5


@pytest.mark.asyncio
async def test_boundary_15_30_polls_normally():
    """15:30:00은 정규장 마감 시각이지만 동시호가 윈도우는 15:30 직전까지(미포함).
    이 시각부터는 폴링을 정상 수행해야 한다 (체결내역이 도착하기 시작하는 시점).
    """
    kis = AsyncMock()
    kis.get_executions = AsyncMock(return_value=[])
    executor = BaseOrderExecutor(kis, db=MagicMock())

    boundary_now = datetime(2026, 5, 14, 15, 30, 0, tzinfo=KST)
    with (
        patch(
            "app.worker.trading.executor.base_executor.now_kst",
            return_value=boundary_now,
        ),
        patch(
            "app.worker.trading.executor.base_executor.asyncio.sleep",
            new=AsyncMock(),
        ),
    ):
        _price, _qty, _executed_at, confirmed = await executor._resolve_execution_fill(
            order_no="0043418900",
            fallback_price=15310,
            fallback_quantity=9,
        )

    assert confirmed is False
    assert kis.get_executions.call_count == 5
