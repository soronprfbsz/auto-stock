"""5분봉 추세 게이트 (`_check_5m_uptrend`) + range_bottom 우회 단위 테스트.

2026-04-27 거래일에 5min_downtrend 898건 / 거래 0건이 관찰되어 마하세븐 원칙을
재해석하고 게이트를 옵션 B+D로 재설계:
  - 옵션 B: 직전 3개 5분봉 모두 음봉이면 차단 (하락 가속)
  - 옵션 D: 직전 3개 5분봉의 종가가 strictly decreasing이면 차단 (거시 우하향)
  - 그 외 통과 — 눌림목 진입(직전 1~2봉 음봉)을 허용해 range_bottom_entry 신호와의 모순 해소.
"""

from datetime import datetime

from app.common.market.timezone import KST
from app.worker.trading.strategy._shared.candle import Candle
from app.worker.trading.strategy._shared.tick.tick_evaluator import TickEventEvaluator
from app.worker.trading.strategy._shared.tick.tick_window import TickWindow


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


# ── 옵션 B+D 게이트 ──


def test_passes_when_all_three_bars_bullish():
    """3봉 모두 양봉 + 종가 우상향이면 통과 (정상 추세)."""
    e = TickEventEvaluator()
    candles = _make_15_candles_pattern([(100, 105), (105, 108), (108, 110)])
    e.update_minute_candles("000001", candles)

    ok, reason = e._check_5m_uptrend("000001")

    assert ok is True, f"통과해야 하지만 실패: {reason}"


def test_passes_when_last_close_equal_to_prev():
    """양봉 3/3 + 마지막 close == 직전 close — 옵션 B+D 모두 미발동, 통과."""
    e = TickEventEvaluator()
    candles = _make_15_candles_pattern([(100, 105), (102, 108), (105, 108)])
    e.update_minute_candles("000001", candles)

    ok, reason = e._check_5m_uptrend("000001")

    assert ok is True, f"통과해야 하지만 실패: {reason}"


def test_blocks_when_all_three_bars_bearish():
    """옵션 B: 직전 3개 5분봉 모두 음봉이면 차단."""
    e = TickEventEvaluator()
    candles = _make_15_candles_pattern([(110, 105), (108, 102), (105, 100)])
    e.update_minute_candles("000001", candles)

    ok, reason = e._check_5m_uptrend("000001")

    assert ok is False
    assert "5m_all_bearish" in reason


def test_blocks_when_closes_strictly_decreasing():
    """옵션 D: 종가가 strictly decreasing이면 양봉 섞여 있어도 차단."""
    e = TickEventEvaluator()
    # 그룹별 open→close: (100→110, 양봉), (108→102, 음봉), (101→100, 음봉)
    # closes = [110, 102, 100] — strict decreasing. bearish=2 (B 미발동)
    candles = _make_15_candles_pattern([(100, 110), (108, 102), (101, 100)])
    e.update_minute_candles("000001", candles)

    ok, reason = e._check_5m_uptrend("000001")

    assert ok is False
    assert "5m_decreasing_close" in reason


def test_passes_pullback_pattern():
    """눌림목: 1~2봉 음봉이지만 마지막 종가가 회복하면 통과."""
    e = TickEventEvaluator()
    # 그룹별: (100→105, 양봉), (108→102, 음봉), (102→107, 양봉)
    # closes = [105, 102, 107] — 단조감소 아님. bearish=1. 통과.
    candles = _make_15_candles_pattern([(100, 105), (108, 102), (102, 107)])
    e.update_minute_candles("000001", candles)

    ok, reason = e._check_5m_uptrend("000001")

    assert ok is True, f"눌림목 통과해야 하지만 실패: {reason}"


def test_passes_when_one_up_no_decreasing():
    """양봉 1개여도 종가가 단조감소 아니면 통과 (이전 게이트는 차단했음)."""
    e = TickEventEvaluator()
    # 그룹별: (110→100, 음봉), (102→110, 양봉), (110→100, 음봉)
    # closes = [100, 110, 100] — 단조감소 아님. bearish=2. 통과.
    candles = _make_15_candles_pattern([(110, 100), (102, 110), (110, 100)])
    e.update_minute_candles("000001", candles)

    ok, reason = e._check_5m_uptrend("000001")

    assert ok is True, f"통과해야 하지만 실패: {reason}"


def test_blocks_when_minutes_insufficient():
    """1분봉 15개 미만이면 차단."""
    e = TickEventEvaluator()
    candles = [_make_candle(100, 101, 99, 100) for _ in range(10)]
    e.update_minute_candles("000001", candles)

    ok, reason = e._check_5m_uptrend("000001")

    assert ok is False
    assert "insufficient" in reason


# ── range_bottom 후보 사전 체크 ──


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
