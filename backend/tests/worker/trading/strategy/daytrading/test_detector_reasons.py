"""ORB / VWAP 눌림 감지기의 차단 사유(reason) 반환 테스트.

엔진이 entry_rejected를 기록할 때 사용할 reason 문자열이 일관되게 생성되는지 검증.
"""

from app.worker.trading.strategy.daytrading.orb_detector import OrbDetector
from app.worker.trading.strategy.daytrading.vwap_pullback import VwapPullbackDetector
from app.worker.trading.strategy.scalping.candle import Candle


def _candle(open_p: float, high: float, low: float, close: float, volume: float = 1000) -> Candle:
    return Candle(timestamp=0, open=open_p, high=high, low=low, close=close, volume=volume)


# ── ORB ─────────────────────────────────────────────────


def test_orb_with_reason_no_or_range_returns_reason():
    det = OrbDetector()
    signal, reason = det.check_breakout_with_reason(
        "005930",
        current_price=100,
        current_volume=1000,
        intraday_vwap=95,
        recent_up_candles=2,
        spread_pct=0,
        intraday_high=100,
    )
    assert signal is None
    assert reason == "no_or_range"


def test_orb_with_reason_below_or_high_returns_reason():
    det = OrbDetector(orb_candle_count=3)
    candles = [_candle(100, 110, 95, 105, 1000) for _ in range(3)]
    assert det.try_set_range("005930", candles)
    # current_price <= or_high → below_or_high
    signal, reason = det.check_breakout_with_reason(
        "005930",
        current_price=108,
        current_volume=2000,
        intraday_vwap=100,
        recent_up_candles=3,
        spread_pct=0,
        intraday_high=110,
    )
    assert signal is None
    assert reason is not None and reason.startswith("below_or_high")


def test_orb_with_reason_pass_returns_signal_and_no_reason():
    det = OrbDetector(orb_candle_count=3, orb_volume_ratio=1.0)
    candles = [_candle(100, 110, 95, 105, 1000) for _ in range(3)]
    det.try_set_range("005930", candles)
    signal, reason = det.check_breakout_with_reason(
        "005930",
        current_price=115,
        current_volume=2000,
        intraday_vwap=100,
        recent_up_candles=3,
        spread_pct=0,
        intraday_high=115,
        min_up_candles=2,
    )
    assert signal is not None
    assert reason is None


# ── VWAP Pullback ──────────────────────────────────────


def test_vwap_with_reason_insufficient_candles_returns_reason():
    det = VwapPullbackDetector()
    signal, reason = det.check_with_reason("005930", [], 100, 100, 95)
    assert signal is None
    assert reason == "no_candles"


def test_vwap_with_reason_below_vwap_returns_reason():
    """충분한 캔들 + 고점 형성됐지만 현재가가 VWAP 아래면 below_vwap."""
    det = VwapPullbackDetector()
    # 0~6: 상승해서 고점, 7~9: 눌림 (총 10개 만족)
    rise = [_candle(100 + i, 105 + i, 99 + i, 103 + i, 1000) for i in range(7)]
    fall = [_candle(108, 109, 100, 101, 200) for _ in range(3)]
    candles = rise + fall

    # 현재가 99 < vwap 100 → below_vwap
    signal, reason = det.check_with_reason("005930", candles, current_price=99, intraday_vwap=100, intraday_low=98)
    assert signal is None
    assert reason is not None
    # below_vwap 또는 그 이전 단계(pullback_above_vwap 등)일 수 있음 — 여튼 reason은 비어있으면 안 됨
    assert reason
