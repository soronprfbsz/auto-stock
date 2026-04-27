"""5분봉 추세 게이트 (`_check_5m_uptrend`) + range_bottom 우회 단위 테스트.

2026-04-27 거래일에 5min_downtrend 898건 / 거래 0건이 관찰되어 적용한 fix:
  - Fix 1: REQUIRE_5M_RISING_CLOSE 기본값을 False로 (last_close 강제 상승 조건 제거)
  - Fix 2: range_bottom 후보일 때 5min gate 우회 (눌림목 신호와 모순 해소)
"""

from datetime import datetime

from app.common.market.timezone import KST
from app.worker.trading.strategy.scalping.candle import Candle
from app.worker.trading.strategy.scalping.tick_evaluator import (
    REQUIRE_5M_RISING_CLOSE,
    TickEventEvaluator,
)
from app.worker.trading.strategy.scalping.tick_window import TickWindow


def _make_candle(open_: float, high: float, low: float, close: float) -> Candle:
    return Candle(
        timestamp=datetime.now(KST),
        open=open_,
        high=high,
        low=low,
        close=close,
        volume=1000,
    )


def _make_15_candles_pattern(group_open_close: list[tuple[float, float]]) -> list[Candle]:
    """3그룹 × 5개 1분봉 = 15개. 각 그룹은 (open, close)로 정의한다.

    그룹의 1분봉 5개는 open→close 사이를 선형 보간한다. 최신 먼저 정렬해서 반환.
    """
    assert len(group_open_close) == 3
    candles: list[Candle] = []
    for go, gc in group_open_close:
        for i in range(5):
            t = i / 4.0
            price = go + (gc - go) * t
            candles.append(_make_candle(open_=price, high=price + 1, low=price - 1, close=price))
    return list(reversed(candles))


def test_default_does_not_require_rising_close():
    """Fix 1: 기본 evaluator는 last_close 상승을 요구하지 않는다."""
    assert REQUIRE_5M_RISING_CLOSE is False, "기본값이 False여야 한다 (Fix 1)"
    e = TickEventEvaluator()
    # 3개 5분봉 모두 양봉, 마지막 close == 직전 close (이전 동작에서는 not_rising으로 차단)
    candles = _make_15_candles_pattern([(100, 105), (102, 108), (105, 108)])
    e.update_minute_candles("000001", candles)

    ok, reason = e._check_5m_uptrend("000001")

    assert ok is True, f"통과해야 하지만 실패: {reason}"


def test_explicit_require_rising_close_still_blocks():
    """후방 호환: 명시적으로 require_5m_rising_close=True를 주면 기존 동작 유지."""
    e = TickEventEvaluator(require_5m_rising_close=True)
    candles = _make_15_candles_pattern([(100, 105), (102, 108), (105, 108)])
    e.update_minute_candles("000001", candles)

    ok, reason = e._check_5m_uptrend("000001")

    assert ok is False
    assert "not_rising" in reason


def test_5m_gate_blocks_when_zero_up_candles():
    """3개 5분봉 모두 음봉이면 차단 — Fix 1이 이 동작을 깨지 않음."""
    e = TickEventEvaluator()
    candles = _make_15_candles_pattern([(110, 105), (108, 102), (105, 100)])
    e.update_minute_candles("000001", candles)

    ok, reason = e._check_5m_uptrend("000001")

    assert ok is False
    assert "up=0" in reason


def test_5m_gate_blocks_when_only_one_up_candle():
    """양봉이 1개뿐이면 차단 — Fix 1이 이 동작을 깨지 않음."""
    e = TickEventEvaluator()
    candles = _make_15_candles_pattern([(110, 100), (102, 110), (110, 100)])
    e.update_minute_candles("000001", candles)

    ok, reason = e._check_5m_uptrend("000001")

    assert ok is False
    assert "up=1" in reason


def test_5m_gate_blocks_when_minutes_insufficient():
    """1분봉 15개 미만이면 차단."""
    e = TickEventEvaluator()
    candles = [_make_candle(100, 101, 99, 100) for _ in range(10)]
    e.update_minute_candles("000001", candles)

    ok, reason = e._check_5m_uptrend("000001")

    assert ok is False
    assert "insufficient" in reason


# ── Fix 2: range_bottom 후보 사전 체크 ──


def _push_tick(window: TickWindow, price: int, acc_vol: int, acc_val: int) -> None:
    window.add_tick(
        {
            "type": "tick",
            "current_price": str(price),
            "accumulated_volume": str(acc_vol),
            "accumulated_trade_value": str(acc_val),
            "execution_strength": "100.0",
            "trade_sign": "1",
        }
    )


def test_is_range_bottom_candidate_true_at_low_position():
    """현재가가 60초 윈도우의 하단 + 충분한 변동폭이면 range_bottom 후보."""
    e = TickEventEvaluator()
    window = TickWindow(window_sec=60.0)
    # 가격 추이: 100 → 102 → 104 → 102 → 100. 윈도우 high=104, low=100, current=100
    # range_width = (104-100)/100 = 4% > 0.3%, position = (100-100)/(104-100) = 0 < 0.3
    for i, price in enumerate([100, 102, 104, 102, 100]):
        _push_tick(window, price=price, acc_vol=(i + 1) * 100, acc_val=(i + 1) * 100 * price)
    e._tick_windows["000001"] = window

    assert e._is_range_bottom_candidate("000001", current_price=100.0) is True


def test_is_range_bottom_candidate_false_at_top():
    """현재가가 윈도우 상단이면 range_bottom 아님."""
    e = TickEventEvaluator()
    window = TickWindow(window_sec=60.0)
    for i, price in enumerate([100, 102, 100, 102, 104]):
        _push_tick(window, price=price, acc_vol=(i + 1) * 100, acc_val=(i + 1) * 100 * price)
    e._tick_windows["000001"] = window

    assert e._is_range_bottom_candidate("000001", current_price=104.0) is False


def test_is_range_bottom_candidate_false_when_window_missing():
    """tick 데이터가 없는 종목은 후보 아님 (False — 게이트가 정상 작동)."""
    e = TickEventEvaluator()

    assert e._is_range_bottom_candidate("000001", current_price=100.0) is False
