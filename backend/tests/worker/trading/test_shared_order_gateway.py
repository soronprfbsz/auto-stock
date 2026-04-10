"""SharedOrderGateway 단위 테스트"""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.worker.trading.shared_order_gateway import SharedOrderGateway


@pytest.fixture
def mock_kis_stock():
    kis = MagicMock()
    kis.buy_order = AsyncMock(return_value=MagicMock(is_success=True, order_no="ORD001"))
    kis.sell_order = AsyncMock(return_value=MagicMock(is_success=True, order_no="ORD002"))
    kis.get_price = AsyncMock(return_value=MagicMock(stock_name="samsung"))
    return kis


@pytest.fixture
def mock_db():
    db = AsyncMock()
    db.add = MagicMock()
    db.commit = AsyncMock()
    db.refresh = AsyncMock()
    db.execute = AsyncMock(return_value=MagicMock(scalar_one_or_none=MagicMock(return_value=None)))
    return db


@pytest.fixture
def gateway(mock_kis_stock, mock_db):
    return SharedOrderGateway(mock_kis_stock, mock_db)


@pytest.mark.asyncio
async def test_same_stock_orders_serialized(gateway, mock_kis_stock):
    """동일 종목 주문이 직렬화되는지 확인"""
    call_order = []

    async def slow_buy(*args, **kwargs):
        call_order.append("buy_start")
        await asyncio.sleep(0.05)
        call_order.append("buy_end")
        return MagicMock(is_success=True, order_no="B1")

    async def fast_sell(*args, **kwargs):
        call_order.append("sell_start")
        call_order.append("sell_end")
        return MagicMock(is_success=True, order_no="S1")

    mock_kis_stock.buy_order = slow_buy
    mock_kis_stock.sell_order = fast_sell

    with patch("app.worker.trading.executor.base_executor.IS_DEV", False):
        await asyncio.gather(
            gateway.execute_buy("scalping", "005930", 10, 0, estimated_price=70000),
            gateway.execute_sell("swing", "005930", 5, 0, estimated_price=70000),
        )

    assert call_order.index("buy_end") < call_order.index("sell_start")


@pytest.mark.asyncio
async def test_different_stocks_parallel(gateway, mock_kis_stock):
    """다른 종목 주문은 병렬 실행"""
    call_times = {}

    async def timed_buy(stock_code, *args, **kwargs):
        call_times[stock_code] = asyncio.get_event_loop().time()
        await asyncio.sleep(0.05)
        return MagicMock(is_success=True, order_no=f"B_{stock_code}")

    mock_kis_stock.buy_order = timed_buy

    with patch("app.worker.trading.executor.base_executor.IS_DEV", False):
        await asyncio.gather(
            gateway.execute_buy("scalping", "005930", 10, 0, estimated_price=70000),
            gateway.execute_buy("swing", "000660", 5, 0, estimated_price=150000),
        )

    diff = abs(call_times["005930"] - call_times["000660"])
    assert diff < 0.04


@pytest.mark.asyncio
async def test_trade_recorded_with_strategy_type(gateway, mock_db):
    """거래 기록에 strategy_type이 올바르게 설정되는지"""
    trade = await gateway.execute_buy("scalping", "005930", 10, 0, estimated_price=70000)
    added_obj = mock_db.add.call_args[0][0]
    assert added_obj.strategy_type == "scalping"
