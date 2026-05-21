from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.common.market.timezone import KST
from app.domains.portfolio.services import PortfolioService


def _today_key() -> str:
    return datetime.now(KST).strftime("%Y-%m-%d")


def _key_offset(days: int) -> str:
    today = datetime.now(KST).replace(hour=0, minute=0, second=0, microsecond=0)
    return (today - timedelta(days=days)).strftime("%Y-%m-%d")


def _patch_pnl(rows: list[dict]):
    """TradeService(...).get_daily_pnl()이 rows를 반환하도록 패치."""
    service_instance = MagicMock()
    service_instance.get_daily_pnl = AsyncMock(return_value=rows)
    return patch(
        "app.domains.trade.services.TradeService",
        return_value=service_instance,
    )


@pytest.mark.asyncio
async def test_equity_curve_no_pnl_returns_flat_curve():
    with (
        patch(
            "app.domains.portfolio.services.PortfolioService._get_current_net_asset",
            new=AsyncMock(return_value=10_000_000),
        ),
        patch(
            "app.domains.portfolio.services.get_trading_mode",
            new=AsyncMock(return_value="real"),
        ),
        _patch_pnl([]),
    ):
        result = await PortfolioService.get_equity_curve(AsyncMock(), AsyncMock(), days=30)
    assert len(result) == 30
    assert all(p.net_asset == 10_000_000 for p in result)


@pytest.mark.asyncio
async def test_equity_curve_loss_yesterday_makes_prior_days_higher():
    """Yesterday realized -1,000,000 loss → days before yesterday should be 1M higher than today."""
    rows = [{"date": _key_offset(1), "profit": -1_000_000}]
    with (
        patch(
            "app.domains.portfolio.services.PortfolioService._get_current_net_asset",
            new=AsyncMock(return_value=10_000_000),
        ),
        patch(
            "app.domains.portfolio.services.get_trading_mode",
            new=AsyncMock(return_value="real"),
        ),
        _patch_pnl(rows),
    ):
        result = await PortfolioService.get_equity_curve(AsyncMock(), AsyncMock(), days=5)
    # result는 oldest → today 순. 끝(today)=10M, 어제까지=10M, 그 이전(2일전 ~)=11M
    assert result[-1].net_asset == 10_000_000  # today
    assert result[-2].net_asset == 10_000_000  # yesterday (loss occurred during this day)
    assert result[-3].net_asset == 11_000_000  # before yesterday's loss
    assert result[0].net_asset == 11_000_000


@pytest.mark.asyncio
async def test_equity_curve_profit_yesterday_makes_prior_days_lower():
    """Yesterday realized +500,000 profit → prior days should be 500K lower than today."""
    rows = [{"date": _key_offset(1), "profit": 500_000}]
    with (
        patch(
            "app.domains.portfolio.services.PortfolioService._get_current_net_asset",
            new=AsyncMock(return_value=10_000_000),
        ),
        patch(
            "app.domains.portfolio.services.get_trading_mode",
            new=AsyncMock(return_value="real"),
        ),
        _patch_pnl(rows),
    ):
        result = await PortfolioService.get_equity_curve(AsyncMock(), AsyncMock(), days=5)
    assert result[-1].net_asset == 10_000_000  # today
    assert result[-2].net_asset == 10_000_000  # yesterday
    assert result[-3].net_asset == 9_500_000  # before yesterday's gain
