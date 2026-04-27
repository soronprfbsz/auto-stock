"""5분봉 추세 게이트 (`_check_5m_uptrend`) 단위 테스트.

2026-04-27 거래일에 5min_downtrend 898건 / 거래 0건이 관찰되어 적용한 fix:
  - Fix 1: REQUIRE_5M_RISING_CLOSE 기본값을 False로 (last_close 강제 상승 조건 제거)
"""

from datetime import datetime

from app.common.market.timezone import KST
from app.worker.trading.strategy.scalping.candle import Candle
from app.worker.trading.strategy.scalping.tick_evaluator import (
    REQUIRE_5M_RISING_CLOSE,
    TickEventEvaluator,
)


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
