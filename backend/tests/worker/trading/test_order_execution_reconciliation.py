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


# ── _buy_with_retry / max_buy_retries 가드 ─────────────────────


@pytest.mark.asyncio
async def test_buy_succeeds_first_try_does_not_retry(monkeypatch):
    """첫 시도가 성공이면 재시도 안 함 (이중 체결 방지)."""
    monkeypatch.setattr(base_executor, "IS_DEV", False)
    kis = MagicMock()
    kis.buy_order = AsyncMock(return_value=SimpleNamespace(is_success=True, order_no="ORD1", message=""))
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
        1000,
        estimated_price=1000,
        trading_mode="mock",
        max_buy_retries=2,
    )

    assert trade.status == "filled"
    assert kis.buy_order.await_count == 1


@pytest.mark.asyncio
async def test_buy_fails_then_succeeds_on_retry(monkeypatch):
    """첫 시도 실패 → 재시도 성공 시 filled."""
    monkeypatch.setattr(base_executor, "IS_DEV", False)
    monkeypatch.setattr(base_executor, "_BUY_RETRY_BACKOFFS", [0.0, 0.0])
    kis = MagicMock()
    kis.buy_order = AsyncMock(
        side_effect=[
            SimpleNamespace(is_success=False, order_no="", message="temp error"),
            SimpleNamespace(is_success=True, order_no="ORD2", message=""),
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
        1000,
        estimated_price=1000,
        trading_mode="mock",
        max_buy_retries=2,
    )

    assert trade.status == "filled"
    assert trade.kis_order_no == "ORD2"
    assert kis.buy_order.await_count == 2


@pytest.mark.asyncio
async def test_buy_all_retries_fail_returns_rejected(monkeypatch):
    """max_buy_retries 모두 실패 시 rejected, 호출 횟수 = 1 + max_retries."""
    monkeypatch.setattr(base_executor, "IS_DEV", False)
    monkeypatch.setattr(base_executor, "_BUY_RETRY_BACKOFFS", [0.0, 0.0])
    kis = MagicMock()
    kis.buy_order = AsyncMock(return_value=SimpleNamespace(is_success=False, order_no="", message="rejected"))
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
        1000,
        estimated_price=1000,
        trading_mode="mock",
        max_buy_retries=2,
    )

    assert trade.status == "rejected"
    assert kis.buy_order.await_count == 3  # 첫 시도 + 2회 재시도


@pytest.mark.asyncio
async def test_buy_retries_on_exception(monkeypatch):
    """exception 발생 시도도 재시도 카운트에 포함, 다음에 성공하면 filled."""
    monkeypatch.setattr(base_executor, "IS_DEV", False)
    monkeypatch.setattr(base_executor, "_BUY_RETRY_BACKOFFS", [0.0, 0.0])
    kis = MagicMock()
    kis.buy_order = AsyncMock(
        side_effect=[
            RuntimeError("network"),
            SimpleNamespace(is_success=True, order_no="ORD3", message=""),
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
        1000,
        estimated_price=1000,
        trading_mode="mock",
        max_buy_retries=2,
    )

    assert trade.status == "filled"
    assert kis.buy_order.await_count == 2


@pytest.mark.asyncio
async def test_sell_does_not_retry_even_with_retries_kwarg(monkeypatch):
    """매도는 retry 적용 안 됨 (max_buy_retries는 buy에만 의미)."""
    monkeypatch.setattr(base_executor, "IS_DEV", False)
    kis = MagicMock()
    kis.sell_order = AsyncMock(return_value=SimpleNamespace(is_success=False, order_no="", message="rej"))
    db = AsyncMock()
    db.add = MagicMock()
    db.commit = AsyncMock()
    db.refresh = AsyncMock()

    executor = BaseOrderExecutor(kis, db)
    trade = await executor.execute_order(
        "scalping",
        "005930",
        "삼성전자",
        "sell",
        10,
        1000,
        estimated_price=1000,
        trading_mode="real",
        max_buy_retries=5,
    )

    assert trade.status == "rejected"
    assert kis.sell_order.await_count == 1
