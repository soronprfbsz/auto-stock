"""데이트레이딩 진입 품질 게이트 — 2026-06-01 진입피처 백테스트 기반.

KIS 1분봉 재구성(38 라운드트립) 분석: 이긴 거래는 진입 직전 5분 모멘텀이 뚜렷이
높고(+1.04% vs loss +0.35%), VWAP 위 '틱 하나 뻥튀기'(체결가만 순간 VWAP 위, 봉은
아래) 진입이 손실에 몰렸다(유한양행 000100 사례). 두 게이트를 추가/강화:
  - min_pre5m_change_pct 를 양수 임계로도 쓸 수 있게 (상승 모멘텀 요구)
  - min_above_vwap_pct 버퍼 — VWAP×(1+버퍼) 초과만 통과 (틱 뻥튀기 차단)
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


# --- 모멘텀 게이트 (양수 임계) ---


@pytest.mark.asyncio
async def test_blocks_when_pre5m_below_positive_threshold():
    """min_pre5m_change_pct=+0.2% — 직전 5분 +0.1% (모멘텀 부족) 차단."""
    f = DayTradingOrderFilter({"min_pre5m_change_pct": 0.002})
    f._require_above_vwap = False
    kis = _stub_kis_stock()
    ok, reason = await f.check(
        kis,
        stock_code="000100",
        current_price=5000,
        intraday_vwap=4950,
        intraday_high=5010,
        recent_up_candles=3,
        prev_close=4950,
        pre5m_change_pct=0.001,
    )
    assert ok is False
    assert "모멘텀 부족" in reason


@pytest.mark.asyncio
async def test_allows_when_pre5m_above_positive_threshold():
    """직전 5분 +0.5% (>+0.2%) → 모멘텀 게이트 통과."""
    f = DayTradingOrderFilter({"min_pre5m_change_pct": 0.002})
    f._require_above_vwap = False
    kis = _stub_kis_stock()
    ok, reason = await f.check(
        kis,
        stock_code="000100",
        current_price=5000,
        intraday_vwap=4950,
        intraday_high=5010,
        recent_up_candles=3,
        prev_close=4950,
        pre5m_change_pct=0.005,
    )
    assert "모멘텀 부족" not in reason and "하락 추세" not in reason


@pytest.mark.asyncio
async def test_negative_threshold_still_blocks_downtrend_with_legacy_message():
    """음수 임계는 기존 동작·메시지('하락 추세') 보존 (하위호환)."""
    f = DayTradingOrderFilter({"min_pre5m_change_pct": -0.015})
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
        pre5m_change_pct=-0.0221,
    )
    assert ok is False
    assert "직전 5분 하락 추세" in reason


# --- VWAP 위 게이트 (직전 완성봉 종가 기준) ---


@pytest.mark.asyncio
async def test_blocks_when_candle_close_below_vwap_despite_tick_above():
    """유한양행 케이스: 체결 틱(83500)은 VWAP 위지만 직전 완성봉 종가(83400)는
    VWAP(83410) 아래 → 틱 뻥튀기로 보고 차단."""
    f = DayTradingOrderFilter({})  # require_above_vwap 기본 True, 버퍼 0
    kis = _stub_kis_stock()
    ok, reason = await f.check(
        kis,
        stock_code="000100",
        current_price=83500,  # 틱은 VWAP 위
        intraday_vwap=83410,
        intraday_high=83600,
        recent_up_candles=3,
        pre5m_change_pct=0.005,
        recent_candle_close=83400,  # 봉종가는 VWAP 아래
    )
    assert ok is False
    assert "VWAP" in reason


@pytest.mark.asyncio
async def test_allows_when_candle_close_above_vwap():
    """직전 완성봉 종가가 VWAP 위 → VWAP 게이트 통과."""
    f = DayTradingOrderFilter({})
    kis = _stub_kis_stock()
    ok, reason = await f.check(
        kis,
        stock_code="018470",
        current_price=83600,
        intraday_vwap=83410,
        intraday_high=83650,
        recent_up_candles=3,
        pre5m_change_pct=0.005,
        recent_candle_close=83560,  # 봉종가 +0.18% (VWAP 위)
    )
    assert "VWAP" not in reason


@pytest.mark.asyncio
async def test_vwap_falls_back_to_current_price_when_no_candle_close():
    """recent_candle_close=None → 현재가로 평가 (하위호환)."""
    f = DayTradingOrderFilter({})
    kis = _stub_kis_stock()
    ok_eq, _ = await f.check(
        kis,
        stock_code="000100",
        current_price=83410,
        intraday_vwap=83410,
        intraday_high=83600,
        recent_up_candles=3,
        pre5m_change_pct=0.005,
    )
    assert ok_eq is False  # current==vwap 차단 (기존 동작)
    _, reason_gt = await f.check(
        kis,
        stock_code="000100",
        current_price=83500,
        intraday_vwap=83410,
        intraday_high=83550,
        recent_up_candles=3,
        pre5m_change_pct=0.005,
    )
    assert "VWAP" not in reason_gt


@pytest.mark.asyncio
async def test_vwap_buffer_adds_margin():
    """min_above_vwap_pct=0.2% — 봉종가가 VWAP 위 +0.1%(버퍼 미달)면 차단."""
    f = DayTradingOrderFilter({"min_above_vwap_pct": 0.002})
    kis = _stub_kis_stock()
    ok, reason = await f.check(
        kis,
        stock_code="000100",
        current_price=83600,
        intraday_vwap=83410,
        intraday_high=83600,
        recent_up_candles=3,
        pre5m_change_pct=0.005,
        recent_candle_close=83493,  # +0.10% (< 0.2% 버퍼)
    )
    assert ok is False
    assert "VWAP" in reason
