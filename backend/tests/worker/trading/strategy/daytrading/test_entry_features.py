"""데이트레이딩 진입 피처 계측 테스트.

scan_detail context에 남길 진입 시점 피처(pre5m_change_pct·vwap_gap_pct·
intraday_pullback_pct·or_width_pct)를 계산하는 순수 함수. 게이트 로직과 무관한
분석/계측용이며, 다음 전략튜닝 분석에서 "수익 내는 진입조건"을 데이터로 특정하기
위한 입력이다.
"""

from datetime import datetime, timezone

from app.worker.trading.strategy._shared.candle import Candle
from app.worker.trading.strategy.daytrading.entry_features import (
    compute_entry_features,
    rejected_entry_context,
)


def _c(close: float, high: float | None = None, low: float | None = None) -> Candle:
    return Candle(
        timestamp=datetime.now(timezone.utc),
        open=close,
        high=high if high is not None else close,
        low=low if low is not None else close,
        close=close,
        volume=1000,
    )


def test_pre5m_change_uses_sixth_last_candle():
    """직전 5분 모멘텀 = 현재가 vs candles[-6].close."""
    candles = [_c(100), _c(101), _c(102), _c(103), _c(104), _c(105)]
    feats = compute_entry_features(current_price=110, vwap=108, intraday_high=110, candles=candles)
    # candles[-6].close = 100 → (110-100)/100 = 0.10
    assert feats["pre5m_change_pct"] == 0.10


def test_pre5m_change_none_when_too_few_candles():
    candles = [_c(100), _c(101)]
    feats = compute_entry_features(current_price=110, vwap=108, intraday_high=110, candles=candles)
    assert feats["pre5m_change_pct"] is None


def test_vwap_gap_positive_above_below_negative():
    feats = compute_entry_features(current_price=110, vwap=100, intraday_high=110, candles=[])
    assert feats["vwap_gap_pct"] == 0.10  # VWAP +10% 위
    feats2 = compute_entry_features(current_price=95, vwap=100, intraday_high=110, candles=[])
    assert feats2["vwap_gap_pct"] == -0.05  # VWAP 아래


def test_intraday_pullback_from_high():
    feats = compute_entry_features(current_price=95, vwap=90, intraday_high=100, candles=[])
    # (100-95)/100 = 0.05
    assert feats["intraday_pullback_pct"] == 0.05


def test_or_width_set_only_with_orb():
    feats = compute_entry_features(
        current_price=110,
        vwap=108,
        intraday_high=110,
        candles=[],
        or_high=105,
        or_low=95,
    )
    # mid=100, width=(105-95)/100 = 0.10
    assert feats["or_width_pct"] == 0.10


def test_or_width_absent_without_orb():
    feats = compute_entry_features(current_price=110, vwap=108, intraday_high=110, candles=[])
    assert "or_width_pct" not in feats


def test_guards_zero_denominators():
    feats = compute_entry_features(current_price=110, vwap=0, intraday_high=0, candles=[])
    assert feats["vwap_gap_pct"] is None
    assert feats["intraday_pullback_pct"] is None


def test_rejected_entry_context_includes_features_and_base_fields():
    """entry_rejected phase 로깅용 context — signal phase와 같은 스키마로 진입 피처를
    포함해(2026-06-18) 거부 틱도 forward 상관 분석 모집단에 들어가게 한다."""
    candles = [_c(100), _c(101), _c(102), _c(103), _c(104), _c(105)]
    ctx = rejected_entry_context(
        current_price=110,
        vwap=100,
        intraday_high=120,
        candles=candles,
        volume=5000,
        recent_up=2,
    )
    # 베이스 필드 (signal ctx와 동일 모양)
    assert ctx["vwap"] == 100
    assert ctx["high"] == 120
    assert ctx["volume"] == 5000
    assert ctx["up_candles"] == 2
    # 진입 피처
    assert ctx["pre5m_change_pct"] == 0.10  # (110-100)/100, candles[-6].close=100
    assert ctx["vwap_gap_pct"] == 0.10  # (110-100)/100
    assert ctx["intraday_pullback_pct"] == (120 - 110) / 120


def test_rejected_entry_context_has_no_or_width():
    """거부 경로는 ORB 신호 미발생이라 or_width_pct 없음 (or_high/or_low 미전달)."""
    candles = [_c(100), _c(101), _c(102), _c(103), _c(104), _c(105)]
    ctx = rejected_entry_context(
        current_price=110, vwap=100, intraday_high=120, candles=candles, volume=1000, recent_up=1
    )
    assert "or_width_pct" not in ctx
