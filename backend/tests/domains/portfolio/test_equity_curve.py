from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest

from app.domains.portfolio.services import PortfolioService


def _make_trade(executed_at, side, total_amount):
    t = AsyncMock()
    t.executed_at = executed_at
    t.side = side
    t.total_amount = total_amount
    t.status = "filled"
    return t


@pytest.mark.asyncio
async def test_equity_curve_empty_trades_returns_flat_curve():
    with (
        patch(
            "app.domains.portfolio.services.PortfolioService._get_current_net_asset",
            new=AsyncMock(return_value=10_000_000),
        ),
        patch(
            "app.domains.portfolio.services.PortfolioService._get_filled_trades_in_window",
            new=AsyncMock(return_value=[]),
        ),
    ):
        result = await PortfolioService.get_equity_curve(AsyncMock(), AsyncMock(), days=30)
    assert len(result) == 30
    assert all(p.net_asset == 10_000_000 for p in result)


@pytest.mark.asyncio
async def test_equity_curve_subtracts_future_cashflows():
    """Yesterday a buy of 1,000,000 (cashflow -1,000,000) → day-before's net_asset
    should be 1,000,000 higher than today's."""
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    yesterday = today - timedelta(days=1)
    trades = [_make_trade(yesterday + timedelta(hours=10), "buy", 1_000_000)]
    with (
        patch(
            "app.domains.portfolio.services.PortfolioService._get_current_net_asset",
            new=AsyncMock(return_value=10_000_000),
        ),
        patch(
            "app.domains.portfolio.services.PortfolioService._get_filled_trades_in_window",
            new=AsyncMock(return_value=trades),
        ),
    ):
        result = await PortfolioService.get_equity_curve(AsyncMock(), AsyncMock(), days=5)
    assert result[-1].net_asset == 10_000_000
    # Before yesterday's buy, cash was 1,000,000 higher
    assert result[-3].net_asset == 11_000_000


@pytest.mark.asyncio
async def test_equity_curve_sell_increases_cashflow():
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    yesterday = today - timedelta(days=1)
    trades = [_make_trade(yesterday + timedelta(hours=10), "sell", 500_000)]
    with (
        patch(
            "app.domains.portfolio.services.PortfolioService._get_current_net_asset",
            new=AsyncMock(return_value=10_000_000),
        ),
        patch(
            "app.domains.portfolio.services.PortfolioService._get_filled_trades_in_window",
            new=AsyncMock(return_value=trades),
        ),
    ):
        result = await PortfolioService.get_equity_curve(AsyncMock(), AsyncMock(), days=5)
    # Before the sell, cash was 500,000 lower
    assert result[-3].net_asset == 9_500_000
