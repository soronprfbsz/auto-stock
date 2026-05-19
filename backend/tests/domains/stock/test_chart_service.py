from unittest.mock import AsyncMock, patch

import pytest

from app.domains.stock.schemas import ChartPeriod
from app.domains.stock.services import StockService


@pytest.mark.asyncio
async def test_chart_data_past_date_uses_minutes_by_date():
    with patch("app.domains.stock.services.create_kis_stock") as mk:
        kis = AsyncMock()
        kis.get_minutes_by_date = AsyncMock(return_value=[])
        kis.get_today_full_minutes = AsyncMock(return_value=[])
        mk.return_value = kis
        await StockService.get_chart_data("005930", ChartPeriod.ONE_DAY, AsyncMock(), db=None, date="2026-05-18")
        kis.get_minutes_by_date.assert_awaited_once_with("005930", "20260518")
        kis.get_today_full_minutes.assert_not_awaited()


@pytest.mark.asyncio
async def test_chart_data_range_uses_daily_price_range():
    with patch("app.domains.stock.services.create_kis_stock") as mk:
        kis = AsyncMock()
        kis.get_daily_price_range = AsyncMock(return_value=[])
        mk.return_value = kis
        await StockService.get_chart_data(
            "005930",
            ChartPeriod.CUSTOM,
            AsyncMock(),
            db=None,
            date_from="2026-04-01",
            date_to="2026-05-01",
        )
        kis.get_daily_price_range.assert_awaited_once_with("005930", "20260401", "20260501")
