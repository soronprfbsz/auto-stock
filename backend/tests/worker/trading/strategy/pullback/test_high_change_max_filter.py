"""PullbackScanner high_change_max 필터 테스트.

전일종가 대비 너무 큰 급등(>= high_change_max) 후 눌림은 평균회귀 실패율이
높아 후보에서 제외한다. 14일 P&L 분석에서 high_change_pct ≤ 16% 종목 승률
+12%p 개선 확인.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.worker.trading.strategy.pullback.scanner import PullbackScanner


def _make_daily(close_price: int) -> SimpleNamespace:
    return SimpleNamespace(close_price=close_price, high_price=close_price, volume=1_000_000)


class _FakeKisStock:
    def __init__(self, daily_prices, price_data) -> None:
        self._daily_prices = daily_prices
        self._price_data = price_data

    async def get_daily_price(self, stock_code: str, period: str = "D"):
        return self._daily_prices

    async def get_price(self, stock_code: str):
        return self._price_data


def _make_scanner(*, high_change_max: float = 1.0) -> PullbackScanner:
    return PullbackScanner(
        {
            "high_change_min": 0.07,
            "high_change_max": high_change_max,
            "pullback_min": 0.05,
            "pullback_max": 0.10,
            "min_trading_value": 1_000_000,  # 테스트라 낮춤
            "ma_short": 5,
            "ma_long": 20,
            "max_bearish_candles": 3,
            "min_score": 0,
        }
    )


@pytest.mark.asyncio
async def test_pullback_excludes_excessive_high_change(monkeypatch):
    """high_change_max=0.20 일 때 +30% 급등 후 눌림은 excessive_high_change 사유로 제외."""
    scanner = _make_scanner(high_change_max=0.20)
    # 전일 종가 1000, 오늘 고가 1300 → high_change = +30% (한도 20% 초과)
    daily_prices = [_make_daily(1000)] * 25
    price_data = SimpleNamespace(
        current_price=1200,  # 고가 대비 ~7.7% 눌림
        high_price=1300,
        volume=500_000,
        trading_value=10_000_000_000,
    )
    kis = _FakeKisStock(daily_prices, price_data)

    candidate, rejected = await scanner._evaluate(kis, "005930", "삼성전자")

    assert candidate is None
    assert rejected is not None
    assert rejected.reason == "excessive_high_change"
    assert "0.3000" in rejected.detail
    assert "0.2000" in rejected.detail


@pytest.mark.asyncio
async def test_pullback_passes_when_high_change_within_max():
    """high_change_max=0.20 일 때 +15% 급등 후 눌림은 통과 (다른 필터 모두 만족 가정)."""
    scanner = _make_scanner(high_change_max=0.20)
    # 전일 종가 1000, 오늘 고가 1150 → high_change = +15% (한도 내)
    # 이동평균 충족용 충분한 일봉 + bearish candle 부족용으로 양봉 다수
    daily_prices = []
    for _i in range(25):
        daily_prices.append(
            SimpleNamespace(close_price=1000, high_price=1010, volume=1_000_000, low_price=995, open_price=995)
        )
    price_data = SimpleNamespace(
        current_price=1075,  # 고가 1150 대비 -6.5% (pullback 5~10% 구간)
        high_price=1150,
        volume=500_000,
        trading_value=10_000_000_000,
    )
    kis = _FakeKisStock(daily_prices, price_data)

    _candidate, rejected = await scanner._evaluate(kis, "005930", "삼성전자")

    # high_change_max 필터에 걸리면 안 됨 (다른 사유로 reject 될 수는 있으나
    # excessive_high_change 사유는 아니어야 함)
    if rejected is not None:
        assert rejected.reason != "excessive_high_change"


@pytest.mark.asyncio
async def test_pullback_high_change_max_default_unlimited():
    """high_change_max 미지정 시 기본 1.0(=100%)으로 사실상 상한 없음 (backward compat)."""
    scanner = PullbackScanner({})  # 모든 기본값
    assert scanner._high_change_max == 1.0
