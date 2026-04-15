"""ScalpingMomentumEngine._preload_prior_5d_highs 단위 테스트."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.external.kis.models import DailyPrice
from app.worker.trading.strategy.scalping_momentum.engine import ScalpingMomentumEngine


def _make_engine() -> ScalpingMomentumEngine:
    db = MagicMock()
    redis = MagicMock()
    return ScalpingMomentumEngine(db, redis, strategy_config=None)


def _daily(date: str, high: int) -> DailyPrice:
    return DailyPrice(date=date, close_price=high - 50, open_price=high - 100, high_price=high, low_price=high - 150)


@pytest.mark.asyncio
async def test_preload_prior_5d_highs_stores_max_of_last_5_trading_days():
    engine = _make_engine()
    # KIS 는 최신→과거 순. [0] 당일 제외, [1:6] 이 전일~5일전
    engine._kis_stock = MagicMock()
    engine._kis_stock.get_daily_price = AsyncMock(
        return_value=[
            _daily("20260415", 10500),  # 당일 — 제외
            _daily("20260414", 10200),
            _daily("20260411", 10350),  # 이게 직전 5일 중 최고
            _daily("20260410", 10100),
            _daily("20260409", 10250),
            _daily("20260408", 10180),
            _daily("20260407", 9900),  # 6일전 — 제외
        ]
    )

    await engine._preload_prior_5d_highs(["005930"])
    assert engine._prior_5d_high_cache["005930"] == 10350.0


@pytest.mark.asyncio
async def test_preload_prior_5d_highs_skips_on_empty_response():
    engine = _make_engine()
    engine._kis_stock = MagicMock()
    engine._kis_stock.get_daily_price = AsyncMock(return_value=[])

    await engine._preload_prior_5d_highs(["005930"])
    assert "005930" not in engine._prior_5d_high_cache


@pytest.mark.asyncio
async def test_preload_prior_5d_highs_skips_when_only_current_day():
    """응답이 당일 1건뿐이면 직전 5일이 없음 → 캐시 저장 안 함."""
    engine = _make_engine()
    engine._kis_stock = MagicMock()
    engine._kis_stock.get_daily_price = AsyncMock(return_value=[_daily("20260415", 10500)])

    await engine._preload_prior_5d_highs(["005930"])
    assert "005930" not in engine._prior_5d_high_cache


@pytest.mark.asyncio
async def test_preload_prior_5d_highs_continues_on_per_stock_exception():
    """한 종목 API 실패해도 다음 종목 계속 진행."""
    engine = _make_engine()
    engine._kis_stock = MagicMock()

    calls = {"count": 0}

    async def flaky(code, period="D"):
        calls["count"] += 1
        if code == "BAD":
            raise RuntimeError("api down")
        return [
            _daily("20260415", 10500),  # 당일
            _daily("20260414", 10200),
            _daily("20260411", 10400),
            _daily("20260410", 10100),
            _daily("20260409", 10250),
            _daily("20260408", 10180),
        ]

    engine._kis_stock.get_daily_price = flaky

    await engine._preload_prior_5d_highs(["BAD", "005930"])
    assert "BAD" not in engine._prior_5d_high_cache
    assert engine._prior_5d_high_cache["005930"] == 10400.0
    assert calls["count"] == 2


@pytest.mark.asyncio
async def test_preload_prior_5d_highs_handles_empty_codes():
    engine = _make_engine()
    engine._kis_stock = MagicMock()
    engine._kis_stock.get_daily_price = AsyncMock()

    await engine._preload_prior_5d_highs([])
    engine._kis_stock.get_daily_price.assert_not_called()


@pytest.mark.asyncio
async def test_preload_prior_5d_highs_noop_when_kis_not_initialized():
    engine = _make_engine()
    engine._kis_stock = None
    # 예외 없이 그냥 지나가야 함
    await engine._preload_prior_5d_highs(["005930"])
    assert engine._prior_5d_high_cache == {}
