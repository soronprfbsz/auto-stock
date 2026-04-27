from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.domains.trade.services import TradeService


class StubTradeRepository:
    def __init__(self, trades):
        self._trades = trades

    async def get_filled_count_by_period(self, period_filter=None, strategy_type: str | None = None):
        return len(
            [
                t
                for t in self._trades
                if (not strategy_type or t.strategy_type == strategy_type) and (period_filter is None or True)
            ]
        )

    async def get_filled_trades_by_period(
        self, period_filter=None, side: str | None = None, strategy_type: str | None = None
    ):
        items = self._trades
        if strategy_type:
            items = [t for t in items if t.strategy_type == strategy_type]
        if side:
            items = [t for t in items if t.side == side]
        if period_filter is not None:
            items = [
                t for t in items if getattr(t, "created_at", None) and self._matches_period(t.created_at, period_filter)
            ]
        return items

    async def get_today_filled_count(self, strategy_type: str | None = None):
        return len([t for t in self._trades if (not strategy_type or t.strategy_type == strategy_type)])

    async def get_daily_trades(self, days: int = 30, strategy_type: str | None = None):
        if strategy_type:
            return [t for t in self._trades if t.strategy_type == strategy_type]
        return self._trades

    async def get_buy_avg_prices(self, strategy_type: str | None = None):
        return {"005930": 1000.0}

    async def get_sell_avg_prices(self, strategy_type: str | None = None):
        return {"005930": 1015.0}

    @staticmethod
    def _matches_period(dt: datetime, period_filter) -> bool:
        right = getattr(period_filter, "right", None)
        value = getattr(right, "value", None)
        if isinstance(value, datetime):
            return dt >= value
        return True


@pytest.mark.asyncio
async def test_get_stats_filters_by_strategy_type():
    now = datetime.now(timezone.utc)
    trades = [
        SimpleNamespace(
            id="b1",
            stock_code="005930",
            stock_name="삼성전자",
            side="buy",
            price=1000,
            quantity=10,
            created_at=now - timedelta(minutes=5),
            executed_at=now - timedelta(minutes=5),
            status="filled",
            strategy_type="scalping",
        ),
        SimpleNamespace(
            id="s1",
            stock_code="005930",
            stock_name="삼성전자",
            side="sell",
            price=1020,
            quantity=10,
            created_at=now - timedelta(minutes=4),
            executed_at=now - timedelta(minutes=4),
            status="filled",
            strategy_type="scalping",
        ),
        SimpleNamespace(
            id="b2",
            stock_code="005930",
            stock_name="삼성전자",
            side="buy",
            price=1000,
            quantity=10,
            created_at=now - timedelta(minutes=3),
            executed_at=now - timedelta(minutes=3),
            status="filled",
            strategy_type="swing",
        ),
        SimpleNamespace(
            id="s2",
            stock_code="005930",
            stock_name="삼성전자",
            side="sell",
            price=980,
            quantity=10,
            created_at=now - timedelta(minutes=2),
            executed_at=now - timedelta(minutes=2),
            status="filled",
            strategy_type="swing",
        ),
    ]
    service = TradeService(db=None)
    service._repo = StubTradeRepository(trades)
    service._load_stock_name_map = AsyncMock(return_value={})

    stats = await service.get_stats(strategy_type="scalping")

    assert stats["total_trades"] == 1
    assert stats["win_count"] == 1
    assert stats["loss_count"] == 0


@pytest.mark.asyncio
async def test_get_stats_by_stock_filters_by_strategy_type():
    now = datetime.now(timezone.utc)
    trades = [
        SimpleNamespace(
            id="b1",
            stock_code="005930",
            stock_name="삼성전자",
            side="buy",
            price=1000,
            quantity=10,
            created_at=now - timedelta(minutes=5),
            executed_at=now - timedelta(minutes=5),
            status="filled",
            strategy_type="scalping",
        ),
        SimpleNamespace(
            id="s1",
            stock_code="005930",
            stock_name="삼성전자",
            side="sell",
            price=1020,
            quantity=10,
            created_at=now - timedelta(minutes=4),
            executed_at=now - timedelta(minutes=4),
            status="filled",
            strategy_type="scalping",
        ),
        SimpleNamespace(
            id="b2",
            stock_code="005930",
            stock_name="삼성전자",
            side="buy",
            price=1000,
            quantity=10,
            created_at=now - timedelta(minutes=3),
            executed_at=now - timedelta(minutes=3),
            status="filled",
            strategy_type="swing",
        ),
        SimpleNamespace(
            id="s2",
            stock_code="005930",
            stock_name="삼성전자",
            side="sell",
            price=980,
            quantity=10,
            created_at=now - timedelta(minutes=2),
            executed_at=now - timedelta(minutes=2),
            status="filled",
            strategy_type="swing",
        ),
    ]
    service = TradeService(db=None)
    service._repo = StubTradeRepository(trades)
    service._load_stock_name_map = AsyncMock(return_value={})

    stats = await service.get_stats_by_stock(strategy_type="scalping")

    assert len(stats) == 1
    assert stats[0]["strategy_type"] == "scalping"
    assert stats[0]["total_trades"] == 1
    assert stats[0]["win_count"] == 1


@pytest.mark.asyncio
async def test_get_stats_by_stock_filters_today_sell_matches():
    now = datetime.now(timezone.utc)
    yesterday = now - timedelta(days=1)
    trades = [
        SimpleNamespace(
            id="b1",
            stock_code="005930",
            stock_name="삼성전자",
            side="buy",
            price=1000,
            quantity=10,
            created_at=yesterday,
            executed_at=yesterday,
            status="filled",
            strategy_type="scalping",
        ),
        SimpleNamespace(
            id="s1",
            stock_code="005930",
            stock_name="삼성전자",
            side="sell",
            price=1020,
            quantity=10,
            created_at=yesterday + timedelta(minutes=1),
            executed_at=yesterday + timedelta(minutes=1),
            status="filled",
            strategy_type="scalping",
        ),
        SimpleNamespace(
            id="b2",
            stock_code="000660",
            stock_name="SK하이닉스",
            side="buy",
            price=2000,
            quantity=5,
            created_at=now - timedelta(minutes=2),
            executed_at=now - timedelta(minutes=2),
            status="filled",
            strategy_type="scalping",
        ),
        SimpleNamespace(
            id="s2",
            stock_code="000660",
            stock_name="SK하이닉스",
            side="sell",
            price=2100,
            quantity=5,
            created_at=now - timedelta(minutes=1),
            executed_at=now - timedelta(minutes=1),
            status="filled",
            strategy_type="scalping",
        ),
    ]
    service = TradeService(db=None)
    service._repo = StubTradeRepository(trades)
    service._load_stock_name_map = AsyncMock(return_value={})

    stats = await service.get_stats_by_stock(strategy_type="scalping", period="today")

    assert len(stats) == 1
    assert stats[0]["stock_code"] == "000660"
    assert stats[0]["total_trades"] == 1
