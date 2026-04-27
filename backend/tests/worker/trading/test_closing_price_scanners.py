from types import SimpleNamespace

import pytest

from app.worker.trading.strategy.closing_price.breakout_scanner import BreakoutScanner
from app.worker.trading.strategy.closing_price.scanner import ClosingPriceScanner


def _make_daily(close_price: int, high_price: int | None = None, volume: int = 1_000_000) -> SimpleNamespace:
    return SimpleNamespace(
        close_price=close_price,
        high_price=high_price if high_price is not None else close_price,
        volume=volume,
    )


class FakeKisStock:
    def __init__(self, daily_prices, price_data):
        self._daily_prices = daily_prices
        self._price_data = price_data

    async def get_daily_price(self, stock_code: str, period: str = "D"):
        return self._daily_prices

    async def get_price(self, stock_code: str):
        return self._price_data


@pytest.mark.asyncio
async def test_closing_price_scanner_uses_previous_day_volume():
    scanner = ClosingPriceScanner(
        {
            "volume_ratio_max": 0.5,
            "high_change_min": 0.10,
            "ma_period": 120,
            "min_trading_value": 500_000_000,
            "bb_period": 20,
            "bb_num_std": 2.0,
        }
    )
    daily_prices = [_make_daily(1000, 1010, 500_000)] + [_make_daily(1000, 1010, 2_000_000) for _ in range(130)]
    price_data = SimpleNamespace(current_price=1200, high_price=1200, volume=500_000, trading_value=600_000_000)
    kis = FakeKisStock(daily_prices, price_data)

    candidate, _rejected = await scanner._evaluate(kis, "005930", "삼성전자")

    assert candidate is not None
    assert candidate.prev_volume == 2_000_000
    assert candidate.volume_ratio == pytest.approx(0.25)


@pytest.mark.asyncio
async def test_breakout_scanner_uses_previous_day_reference_and_prior_high():
    scanner = BreakoutScanner(
        {
            "min_change_rate": 0.03,
            "max_change_rate": 0.25,
            "volume_ratio_min": 2.0,
            "close_vs_high_min": 0.95,
            "high_lookback": 20,
            "min_trading_value": 500_000_000,
        }
    )
    daily_prices = [_make_daily(1000, 1010, 1_000_000)]
    daily_prices += [_make_daily(1000, 1100, 400_000) for _ in range(25)]
    price_data = SimpleNamespace(current_price=1110, high_price=1115, volume=1_200_000, trading_value=700_000_000)
    kis = FakeKisStock(daily_prices, price_data)

    candidate, _rejected = await scanner._evaluate(kis, "005930", "삼성전자")

    assert candidate is not None
    assert candidate.prev_close == 1000
    assert candidate.prev_volume == 400_000
    assert candidate.high_20d == 1100
    assert candidate.volume_ratio == pytest.approx(3.0)
