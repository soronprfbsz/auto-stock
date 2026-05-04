"""데이트레이딩 order_filter 신선한 모멘텀(직전 N분 신고가 갱신) 게이트 테스트.

운영 데이터(2026-05-04) 분석에서 LOSS 다수가 일중 변동 5~12% 거의 끝낸 후
모멘텀 소진된 후반에 진입하는 패턴. 직전 N분 안에 신고가 갱신된 "신선한" 종목만
허용해 스테일 모멘텀 종목 차단.
"""

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.worker.trading.strategy.daytrading.order_filter import DayTradingOrderFilter


def _stub_kis_stock():
    kis = MagicMock()
    asking = MagicMock()
    asking.ask_prices = [10100]
    asking.bid_prices = [10000]
    kis.get_asking_price = AsyncMock(return_value=asking)
    return kis


def _make_filter(window_min: int = 45) -> DayTradingOrderFilter:
    f = DayTradingOrderFilter({"min_recent_high_window_min": window_min})
    f._require_above_vwap = False
    return f


@pytest.mark.asyncio
async def test_blocks_when_recent_high_is_stale():
    """직전 45분 안에 신고가 갱신 없음 → 차단."""
    f = _make_filter(45)
    kis = _stub_kis_stock()

    ok, reason = await f.check(
        kis,
        stock_code="005930",
        current_price=10000,
        intraday_vwap=9900,
        intraday_high=10100,  # pullback 1% (max 4% 안)
        recent_up_candles=3,
        prev_close=9800,
        recent_high_is_fresh=False,
    )

    assert ok is False
    assert "스테일 모멘텀" in reason
    assert "45" in reason


@pytest.mark.asyncio
async def test_allows_when_recent_high_is_fresh():
    """직전 45분 안에 신고가 갱신됨 → 통과."""
    f = _make_filter(45)
    kis = _stub_kis_stock()

    ok, reason = await f.check(
        kis,
        stock_code="005930",
        current_price=10000,
        intraday_vwap=9900,
        intraday_high=10500,
        recent_up_candles=3,
        prev_close=9800,
        recent_high_is_fresh=True,
    )

    assert "스테일 모멘텀" not in reason


@pytest.mark.asyncio
async def test_skipped_when_recent_high_is_none():
    """recent_high_is_fresh=None (장 시작 직후 데이터 부족) → 게이트 평가 skip."""
    f = _make_filter(45)
    kis = _stub_kis_stock()

    ok, reason = await f.check(
        kis,
        stock_code="005930",
        current_price=10000,
        intraday_vwap=9900,
        intraday_high=10500,
        recent_up_candles=3,
        prev_close=9800,
        recent_high_is_fresh=None,
    )

    assert "스테일 모멘텀" not in reason


@pytest.mark.asyncio
async def test_disabled_when_window_zero():
    """min_recent_high_window_min=0 (기본) — 어떤 값이든 게이트 비활성."""
    f = _make_filter(0)
    kis = _stub_kis_stock()

    ok, reason = await f.check(
        kis,
        stock_code="005930",
        current_price=10000,
        intraday_vwap=9900,
        intraday_high=10500,
        recent_up_candles=3,
        prev_close=9800,
        recent_high_is_fresh=False,  # 스테일이지만 게이트 비활성
    )

    assert "스테일 모멘텀" not in reason


@pytest.mark.asyncio
async def test_default_value_is_disabled():
    """cfg에 키 없으면 기본 0 (비활성)."""
    f = DayTradingOrderFilter({})
    f._require_above_vwap = False
    kis = _stub_kis_stock()

    ok, reason = await f.check(
        kis,
        stock_code="005930",
        current_price=10000,
        intraday_vwap=9900,
        intraday_high=10500,
        recent_up_candles=3,
        prev_close=9800,
        recent_high_is_fresh=False,
    )

    assert "스테일 모멘텀" not in reason
