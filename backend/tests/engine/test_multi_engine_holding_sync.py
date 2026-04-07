from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.api.portfolio.model import Holding
from app.api.trade.model import Trade
from app.worker.trading.multi_engine import MultiStrategyEngine


class _ScalarResult:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value

    def scalars(self):
        return self

    def all(self):
        return self._value


class _FakeDB:
    def __init__(self, holdings=None, latest_buy=None):
        self.holdings = holdings or []
        self.latest_buy = latest_buy
        self.added = []
        self.committed = False

    async def execute(self, stmt):
        text = str(stmt)
        if 'FROM holding' in text:
            return _ScalarResult(self.holdings)
        if 'FROM trade' in text and 'trade.side = :side_1' in text:
            return _ScalarResult(self.latest_buy)
        return _ScalarResult(None)

    def add(self, obj):
        self.added.append(obj)

    async def commit(self):
        self.committed = True


class _FakeKisStock:
    async def get_balance(self):
        item = SimpleNamespace(
            stock_code="046970",
            stock_name="우리로",
            quantity=115,
            average_price=7900,
        )
        return SimpleNamespace(items=[item])


@pytest.mark.asyncio
async def test_sync_holdings_restores_position_even_with_recent_sell_history():
    latest_buy = Trade(
        stock_code="046970",
        stock_name="우리로",
        side="buy",
        order_type="market",
        quantity=126,
        price=7900,
        total_amount=995400,
        status="filled",
        strategy_type="scalping",
        trading_mode="mock",
        created_at=datetime.now(timezone.utc),
    )
    db = _FakeDB(holdings=[], latest_buy=latest_buy)
    engine = MultiStrategyEngine(db, redis_client=None)

    changed = await engine._sync_holdings_with_kis(_FakeKisStock(), is_mock=True)

    assert changed == 1
    assert db.committed is True
    assert len(db.added) == 1
    restored = db.added[0]
    assert isinstance(restored, Holding)
    assert restored.stock_code == "046970"
    assert restored.quantity == 115
    assert restored.strategy_type == "scalping"
    assert restored.trading_mode == "mock"
