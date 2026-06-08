"""SharedOrderGateway 단위 테스트"""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.worker.trading.executor.order_gateway import SharedOrderGateway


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
    gateway._db.execute.return_value = MagicMock(
        scalar_one_or_none=MagicMock(
            return_value=SimpleNamespace(quantity=5, average_buy_price=70000, stock_name="삼성전자")
        )
    )

    with patch("app.worker.trading.executor.base_executor.IS_DEV", False):
        await asyncio.gather(
            gateway.execute_buy("scalping", "005930", 10, 0, estimated_price=70000),
            gateway.execute_sell("swing", "005930", 5, 0, estimated_price=70000),
        )

    assert call_order.index("buy_end") < call_order.index("sell_start")


@pytest.mark.asyncio
async def test_sell_rejected_without_strategy_holding(gateway, mock_kis_stock):
    """전략별 holding이 없으면 계좌에 같은 종목이 있어도 매도 주문을 보내지 않는다."""
    gateway._db.execute.return_value = MagicMock(scalar_one_or_none=MagicMock(return_value=None))

    trade = await gateway.execute_sell("scalping", "005930", 10, 0, estimated_price=70000)

    assert trade.status == "rejected"
    assert trade.error_message == "전략별 보유 수량 없음"
    mock_kis_stock.sell_order.assert_not_called()


@pytest.mark.asyncio
async def test_sell_capped_to_strategy_holding_quantity(gateway, mock_kis_stock):
    """요청 수량이 해당 전략 holding보다 크면 자기 전략 수량까지만 매도한다."""
    gateway._db.execute.return_value = MagicMock(
        scalar_one_or_none=MagicMock(return_value=SimpleNamespace(quantity=3, average_buy_price=70000))
    )

    with patch("app.worker.trading.executor.base_executor.IS_DEV", False):
        await gateway.execute_sell("scalping", "005930", 10, 0, estimated_price=70000)

    mock_kis_stock.sell_order.assert_awaited_once_with("005930", 3, 0)


@pytest.mark.asyncio
async def test_sell_decrements_holding_quantity(gateway, mock_kis_stock):
    """매도 체결 시 holding 수량을 즉시 차감한다(부분 매도)."""
    holding = SimpleNamespace(quantity=10, average_buy_price=70000, stock_name="삼성전자")
    gateway._db.execute.return_value = MagicMock(scalar_one_or_none=MagicMock(return_value=holding))

    with patch("app.worker.trading.executor.base_executor.IS_DEV", False):
        await gateway.execute_sell("daytrading", "005930", 4, 0, estimated_price=70000)

    assert holding.quantity == 6
    gateway._db.delete.assert_not_called()


@pytest.mark.asyncio
async def test_sell_full_quantity_deletes_holding(gateway, mock_kis_stock):
    """전량 매도 시 holding을 삭제한다 — 재매도 루프 방지."""
    holding = SimpleNamespace(quantity=10, average_buy_price=70000, stock_name="삼성전자")
    gateway._db.execute.return_value = MagicMock(scalar_one_or_none=MagicMock(return_value=holding))

    with patch("app.worker.trading.executor.base_executor.IS_DEV", False):
        await gateway.execute_sell("daytrading", "005930", 10, 0, estimated_price=70000)

    assert holding.quantity <= 0
    gateway._db.delete.assert_awaited_once_with(holding)


@pytest.mark.asyncio
async def test_rejected_sell_does_not_decrement_holding(gateway, mock_kis_stock):
    """매도 거부 시 holding을 차감하지 않는다."""
    holding = SimpleNamespace(quantity=10, average_buy_price=70000, stock_name="삼성전자")
    gateway._db.execute.return_value = MagicMock(scalar_one_or_none=MagicMock(return_value=holding))
    mock_kis_stock.sell_order = AsyncMock(return_value=MagicMock(is_success=False, order_no="", message="거부"))

    with patch("app.worker.trading.executor.base_executor.IS_DEV", False):
        await gateway.execute_sell("daytrading", "005930", 10, 0, estimated_price=70000)

    assert holding.quantity == 10
    gateway._db.delete.assert_not_called()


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
