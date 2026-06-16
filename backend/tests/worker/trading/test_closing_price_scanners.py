from types import SimpleNamespace

import pytest

from app.worker.trading.strategy.closing_price.breakout_scanner import (
    BreakoutScanner,
    compute_realized_vol,
)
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


# === 실현변동성 진입 게이트 (2026-06-16, cf+라이브 교차검증) ===


def test_compute_realized_vol_definition():
    # 평탄 → 변동성 0
    assert compute_realized_vol([1000.0] * 10) == 0.0
    # 수익률 2개 미만 → 0
    assert compute_realized_vol([1000.0]) == 0.0
    assert compute_realized_vol([1000.0, 1100.0]) == 0.0
    # ±10% 교대 → 모표준편차. closes=[1000,1100,990,1089] 수익률=[0.1,-0.1,0.1]
    v = compute_realized_vol([1000.0, 1100.0, 990.0, 1089.0])
    rets = [0.1, -0.1, 0.1]
    m = sum(rets) / 3
    expected = (sum((r - m) ** 2 for r in rets) / 3) ** 0.5
    assert v == pytest.approx(expected)


def _breakout_cfg(**over):
    base = {
        "min_change_rate": 0.03,
        "max_change_rate": 0.25,
        "volume_ratio_min": 2.0,
        "close_vs_high_min": 0.95,
        "high_lookback": 20,
        "min_trading_value": 500_000_000,
        "high_lookback_strong": 0,  # 보너스 비활성(테스트 단순화)
        "high_lookback_strongest": 0,
    }
    base.update(over)
    return base


def _high_vol_breakout_inputs():
    """다른 게이트는 모두 통과하나 진입 직전 종가가 ±10% 교대(고변동)인 입력.
    전고점(prior high)은 1000으로 통일해 today_high=1100 이 신고가 돌파가 되게 한다."""
    daily_prices = [_make_daily(1100, 1100, 1_200_000)]  # index0 = 당일 placeholder
    for k in range(25):  # index1=전일, 종가 1000/900 교대, 고가 1000 통일
        close = 1000 if k % 2 == 0 else 900
        daily_prices.append(_make_daily(close, 1000, 400_000))
    price_data = SimpleNamespace(current_price=1100, high_price=1100, volume=1_200_000, trading_value=700_000_000)
    return daily_prices, price_data


@pytest.mark.asyncio
async def test_breakout_vol_gate_rejects_high_vol():
    scanner = BreakoutScanner(_breakout_cfg(max_realized_vol=0.05))
    daily_prices, price_data = _high_vol_breakout_inputs()
    candidate, rejected = await scanner._evaluate(FakeKisStock(daily_prices, price_data), "005930", "삼성전자")
    assert candidate is None
    assert rejected is not None
    assert rejected.reason == "realized_vol_too_high"


@pytest.mark.asyncio
async def test_breakout_vol_gate_off_when_unset_passes_high_vol():
    # max_realized_vol 미설정 → 게이트 비활성 → 고변동 종목도 통과(현행 동작 불변)
    scanner = BreakoutScanner(_breakout_cfg())
    daily_prices, price_data = _high_vol_breakout_inputs()
    candidate, rejected = await scanner._evaluate(FakeKisStock(daily_prices, price_data), "005930", "삼성전자")
    assert candidate is not None
    assert rejected is None


@pytest.mark.asyncio
async def test_breakout_vol_gate_passes_low_vol():
    # 평탄(저변동) 진입은 게이트 0.05 에서 통과
    scanner = BreakoutScanner(_breakout_cfg(max_realized_vol=0.05))
    daily_prices = [_make_daily(1100, 1100, 1_200_000)]
    daily_prices += [_make_daily(1000, 1000, 400_000) for _ in range(25)]  # 전고가 1000 통일
    price_data = SimpleNamespace(current_price=1100, high_price=1100, volume=1_200_000, trading_value=700_000_000)
    candidate, rejected = await scanner._evaluate(FakeKisStock(daily_prices, price_data), "005930", "삼성전자")
    assert candidate is not None
    assert rejected is None
