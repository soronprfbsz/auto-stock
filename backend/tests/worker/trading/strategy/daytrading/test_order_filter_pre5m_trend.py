"""데이트레이딩 order_filter 직전 5분 하락 추세 차단 테스트.

운영 데이터(2026-05-04) 분석에서 한온시스템 직전 5분 -2.21% 하락 중 VWAP 되돌림
신호로 진입 → 즉시 -2.26% SL hit. VWAP 신호가 추세 지속을 못 거르는 케이스 보호.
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


@pytest.mark.asyncio
async def test_blocks_when_pre5m_falls_below_threshold():
    """직전 5분 -2.21% 하락 → 임계 -1.5% 초과 차단."""
    f = DayTradingOrderFilter({"min_pre5m_change_pct": -0.015})
    kis = _stub_kis_stock()

    ok, reason = await f.check(
        kis,
        stock_code="018880",
        current_price=4860,
        intraday_vwap=4900,  # VWAP 위 보장 위해 current 보다 높지만 require_above_vwap False
        intraday_high=4900,
        recent_up_candles=3,
        prev_close=4970,
        pre5m_change_pct=-0.0221,
    )
    # 단 require_above_vwap 기본 True 라 4860<=4900 에서 먼저 탈락하므로 강제 비활성
    f._require_above_vwap = False

    ok, reason = await f.check(
        kis,
        stock_code="018880",
        current_price=4860,
        intraday_vwap=4900,
        intraday_high=4900,
        recent_up_candles=3,
        prev_close=4970,
        pre5m_change_pct=-0.0221,
    )

    assert ok is False
    assert "직전 5분 하락 추세" in reason


@pytest.mark.asyncio
async def test_allows_when_pre5m_within_threshold():
    """직전 5분 -1.0% (-1.5% 임계 안) → 이 게이트는 통과."""
    f = DayTradingOrderFilter({"min_pre5m_change_pct": -0.015})
    f._require_above_vwap = False
    kis = _stub_kis_stock()

    ok, reason = await f.check(
        kis,
        stock_code="018880",
        current_price=4900,
        intraday_vwap=4880,
        intraday_high=4920,
        recent_up_candles=3,
        prev_close=4950,
        pre5m_change_pct=-0.010,
    )

    assert "직전 5분 하락 추세" not in reason


@pytest.mark.asyncio
async def test_allows_when_pre5m_rising():
    """직전 5분 +1.5% 상승 → 통과."""
    f = DayTradingOrderFilter({"min_pre5m_change_pct": -0.015})
    f._require_above_vwap = False
    kis = _stub_kis_stock()

    ok, reason = await f.check(
        kis,
        stock_code="018880",
        current_price=5000,
        intraday_vwap=4950,
        intraday_high=5020,
        recent_up_candles=3,
        prev_close=4900,
        pre5m_change_pct=0.015,
    )

    assert "직전 5분 하락 추세" not in reason


@pytest.mark.asyncio
async def test_disabled_when_threshold_zero():
    """min_pre5m_change_pct=0 (기본) — 어떤 하락이여도 게이트 비활성."""
    f = DayTradingOrderFilter({})  # 기본 0
    f._require_above_vwap = False
    kis = _stub_kis_stock()

    ok, reason = await f.check(
        kis,
        stock_code="018880",
        current_price=4860,
        intraday_vwap=4800,
        intraday_high=4900,
        recent_up_candles=3,
        prev_close=4970,
        pre5m_change_pct=-0.05,  # -5% 큰 하락
    )

    assert "직전 5분 하락 추세" not in reason


@pytest.mark.asyncio
async def test_skipped_when_pre5m_none():
    """pre5m_change_pct=None (5분봉 데이터 부족) → 게이트 평가 skip."""
    f = DayTradingOrderFilter({"min_pre5m_change_pct": -0.015})
    f._require_above_vwap = False
    kis = _stub_kis_stock()

    ok, reason = await f.check(
        kis,
        stock_code="018880",
        current_price=4900,
        intraday_vwap=4850,
        intraday_high=4920,
        recent_up_candles=3,
        prev_close=4950,
        pre5m_change_pct=None,
    )

    assert "직전 5분 하락 추세" not in reason
