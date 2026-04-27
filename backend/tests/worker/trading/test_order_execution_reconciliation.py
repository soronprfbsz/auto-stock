from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.domains.portfolio.models import Holding
from app.worker.trading.executor import base_executor
from app.worker.trading.executor.base_executor import BaseOrderExecutor
from app.worker.trading.executor.portfolio import PortfolioManager


@pytest.mark.asyncio
async def test_execute_order_uses_kis_execution_fill_price_and_quantity(monkeypatch):
    monkeypatch.setattr(base_executor, "IS_DEV", False)
    kis = MagicMock()
    kis.buy_order = AsyncMock(return_value=SimpleNamespace(is_success=True, order_no="ORD123", message=""))
    kis.get_executions = AsyncMock(
        return_value=[
            SimpleNamespace(
                order_no="ORD123",
                quantity=8,
                total_amount=8080,
                price=1010,
                order_date="20260407",
                order_time="131021",
            )
        ]
    )
    db = AsyncMock()
    db.add = MagicMock()
    db.commit = AsyncMock()
    db.refresh = AsyncMock()

    executor = BaseOrderExecutor(kis, db)
    trade = await executor.execute_order(
        "scalping",
        "005930",
        "삼성전자",
        "buy",
        10,
        0,
        estimated_price=1000,
        trading_mode="real",
    )

    assert trade.price == 1010
    assert trade.quantity == 8
    assert trade.total_amount == 8080
    assert trade.kis_order_no == "ORD123"
    assert trade.executed_at == datetime(2026, 4, 7, 4, 10, 21, tzinfo=timezone.utc)


@pytest.mark.asyncio
async def test_execute_order_normalizes_limit_price_to_tick_unit(monkeypatch):
    monkeypatch.setattr(base_executor, "IS_DEV", False)
    kis = MagicMock()
    kis.buy_order = AsyncMock(return_value=SimpleNamespace(is_success=False, order_no="", message="rejected"))
    db = AsyncMock()
    db.add = MagicMock()
    db.commit = AsyncMock()
    db.refresh = AsyncMock()

    executor = BaseOrderExecutor(kis, db)
    trade = await executor.execute_order(
        "scalping",
        "109070",
        "종목",
        "buy",
        1,
        2552,  # 2,000~5,000원 구간 호가단위 5원
        trading_mode="mock",
    )

    kis.buy_order.assert_awaited_once_with("109070", 1, 2555)
    assert trade.price == 2555


class _ScalarResult:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


class _FakeDB:
    def __init__(self, holding):
        self.holding = holding
        self.committed = False

    async def execute(self, stmt):
        return _ScalarResult(self.holding)

    def add(self, obj):
        self.holding = obj

    async def commit(self):
        self.committed = True


@pytest.mark.asyncio
async def test_portfolio_buy_updates_weighted_average_price():
    holding = Holding(
        stock_code="005930",
        stock_name="삼성전자",
        strategy_type="scalping",
        quantity=10,
        average_buy_price=1000,
        trading_mode="mock",
    )
    db = _FakeDB(holding)
    portfolio = PortfolioManager(db, strategy_type="scalping", trading_mode="mock")

    await portfolio.update_after_buy("005930", "삼성전자", 5, 1100)

    assert holding.quantity == 15
    assert holding.average_buy_price == 1033
    assert db.committed is True
