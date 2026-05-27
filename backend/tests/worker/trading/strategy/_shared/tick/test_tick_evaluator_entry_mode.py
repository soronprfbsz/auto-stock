"""공유 틱 평가기 진입 모드(entry_mode) + 진입창/레인지 게이트 단위·통합 테스트.

검증 대상:
  1. range_bottom_threshold 주입 (코드 상수 0.4 → config 0.25)
  2. 진입창 마감 게이트 (max_entry_hhmm, _is_after_morning)
  3. entry_mode="range_and_vwap": 레인지 하단 AND 당일 VWAP 근처 (둘 다 필수, 확인신호 불요)
  4. 컨슈머 그룹 strategy_type별 격리
"""

from datetime import datetime

from app.common.market.timezone import KST
from app.worker.trading.strategy._shared.candle import Candle
from app.worker.trading.strategy._shared.tick.engine import _consumer_ids_for
from app.worker.trading.strategy._shared.tick.tick_evaluator import (
    RANGE_BOTTOM_THRESHOLD,
    TickEventEvaluator,
    _is_after_morning,
)


def _feed_tick(ev: TickEventEvaluator, code: str, price: int, vol: int = 200_000) -> None:
    ev.on_tick(
        code,
        {
            "type": "tick",
            "current_price": price,
            "accumulated_volume": vol,
            "accumulated_trade_value": vol * price,
            "volume": vol,
            "execution_strength": 150.0,
            "trade_sign": "1",
        },
    )


def _bullish_candles(n: int = 15) -> list[Candle]:
    out = []
    for i in range(n):
        p = 100.0 + i
        out.append(Candle(timestamp=datetime.now(KST), open=p, high=p + 1, low=p - 1, close=p + 0.5, volume=1000))
    return list(reversed(out))


# ── 1. range_bottom_threshold 주입 ──────────────────────────────


class TestRangeBottomThreshold:
    def test_default_is_module_constant(self):
        assert TickEventEvaluator()._range_bottom_threshold == RANGE_BOTTOM_THRESHOLD == 0.4

    def test_constructor_injection(self):
        assert TickEventEvaluator(range_bottom_threshold=0.25)._range_bottom_threshold == 0.25

    def test_configure_screening_injection(self):
        ev = TickEventEvaluator()
        ev.configure_screening(range_bottom_threshold=0.25)
        assert ev._range_bottom_threshold == 0.25

    def test_configure_none_keeps_current(self):
        ev = TickEventEvaluator(range_bottom_threshold=0.25)
        ev.configure_screening(range_bottom_threshold=None)
        assert ev._range_bottom_threshold == 0.25

    def _seed_range(self, ev: TickEventEvaluator, code: str) -> int:
        # range_low=10000, range_high=10100, current=10030 → position=0.30, width=1.0%
        for _ in range(10):
            _feed_tick(ev, code, 10_000)
        _feed_tick(ev, code, 10_100)
        _feed_tick(ev, code, 10_030)
        return 10_030

    def test_candidate_true_at_04_for_position_030(self):
        ev = TickEventEvaluator(range_bottom_threshold=0.4)
        price = self._seed_range(ev, "000001")
        assert ev._is_range_bottom_candidate("000001", price) is True

    def test_candidate_false_at_025_for_position_030(self):
        """threshold 0.25로 조이면 position 0.30은 바닥 후보에서 탈락."""
        ev = TickEventEvaluator(range_bottom_threshold=0.25)
        price = self._seed_range(ev, "000001")
        assert ev._is_range_bottom_candidate("000001", price) is False


# ── 2. 진입창 마감 ──────────────────────────────────────────────


class TestAfterMorningHelper:
    def test_disabled_when_zero(self):
        assert _is_after_morning(1400, 0) is False
        assert _is_after_morning(900, 0) is False

    def test_blocks_at_or_after_max(self):
        assert _is_after_morning(1100, 1100) is True
        assert _is_after_morning(1130, 1100) is True

    def test_passes_before_max(self):
        assert _is_after_morning(1059, 1100) is False
        assert _is_after_morning(900, 1100) is False


class TestMaxEntryHhmmConfig:
    def test_default_off(self):
        assert TickEventEvaluator()._max_entry_hhmm == 0

    def test_configure(self):
        ev = TickEventEvaluator()
        ev.configure_screening(max_entry_hhmm=1100)
        assert ev._max_entry_hhmm == 1100


# ── 3. entry_mode ───────────────────────────────────────────────


class TestEntryModeConfig:
    def test_default_is_multi_signal(self):
        ev = TickEventEvaluator()
        assert ev._entry_mode == "multi_signal"
        assert ev._vwap_max_gap_pct == 0.0

    def test_configure(self):
        ev = TickEventEvaluator()
        ev.configure_screening(entry_mode="range_and_vwap", vwap_max_gap_pct=0.002)
        assert ev._entry_mode == "range_and_vwap"
        assert ev._vwap_max_gap_pct == 0.002

    def test_configure_none_keeps_current(self):
        ev = TickEventEvaluator(entry_mode="range_and_vwap", vwap_max_gap_pct=0.002)
        ev.configure_screening(entry_mode=None, vwap_max_gap_pct=None)
        assert ev._entry_mode == "range_and_vwap"
        assert ev._vwap_max_gap_pct == 0.002


def _setup_range_bottom(ev: TickEventEvaluator, code: str, current: int = 10_000) -> None:
    """range_bottom 후보 + 사전 게이트 통과 환경 구성 (VWAP/확인신호 제외).

    current=range_low(바닥), range_high=current+40 → position≈0, width≈0.4%.
    day_high=10_300 으로 시장리더(min_day_high_change_pct=0.03) 게이트도 통과.
    """
    ev.update_prev_close(code, 9_900)
    ev.update_day_avg_volume(code, 1_000_000)
    ev._day_high[code] = 10_300
    ev._day_open[code] = 9_950.0
    ev.update_minute_candles(code, _bullish_candles(15))
    for _ in range(10):
        _feed_tick(ev, code, current)
    _feed_tick(ev, code, current + 40)  # range_high
    _feed_tick(ev, code, current)  # current = 바닥
    ev._intraday_cum_value.clear()
    ev._intraday_cum_volume.clear()


def _set_day_vwap(ev: TickEventEvaluator, code: str, vwap: int) -> None:
    ev._intraday_cum_volume[code] = 1000
    ev._intraday_cum_value[code] = float(vwap * 1000)


class TestRangeAndVwapEntry:
    """entry_mode='range_and_vwap': 레인지 하단 AND 당일 VWAP 근처/이하 둘 다 필수."""

    def test_both_satisfied_enters_without_confirm(self):
        ev = TickEventEvaluator(entry_mode="range_and_vwap", vwap_max_gap_pct=0.002)
        _setup_range_bottom(ev, "000010", current=10_000)
        _set_day_vwap(ev, "000010", 10_000)  # gap=0 ≤ 0.2% → vwap_ok
        event, reason, details = ev.evaluate_with_reason("000010")
        assert event is not None, f"range AND vwap 충족 → 진입해야 하지만 탈락: {reason}"
        assert "range_bottom_entry" in event.signals
        assert "vwap_reversion_entry" in event.signals
        assert details is not None and details.get("vwap_day_gap") is not None

    def test_range_ok_but_vwap_too_high_rejected(self):
        """레인지 하단이어도 현재가가 VWAP보다 0.2% 넘게 위면 탈락 (AND)."""
        ev = TickEventEvaluator(entry_mode="range_and_vwap", vwap_max_gap_pct=0.002)
        _setup_range_bottom(ev, "000011", current=10_000)
        _set_day_vwap(ev, "000011", 9_900)  # gap=+1.01% > 0.2% → vwap 탈락
        event, reason, _ = ev.evaluate_with_reason("000011")
        assert event is None
        assert "no_entry" in reason and "vwap_gap" in reason

    def test_multi_signal_default_does_not_require_vwap(self):
        """기본(multi_signal) 모드는 VWAP 조건 없이 range_bottom+확인신호로 진입한다.

        VWAP 미주입(day_vwap=0)이어도 range_and_vwap 의 no_day_vwap 로 빠지지 않고,
        range_bottom + 확인신호(volume_spike 등)로 approved 된다(vwap 조건 없음).
        """
        ev = TickEventEvaluator()  # default multi_signal
        _setup_range_bottom(ev, "000012", current=10_000)  # VWAP 미주입
        event, reason, _ = ev.evaluate_with_reason("000012")
        assert event is not None, f"multi_signal 진입해야 하지만 탈락: {reason}"
        assert "range_bottom_entry" in event.signals
        assert "vwap_reversion_entry" not in event.signals  # multi_signal 은 vwap 조건 없음


# ── 4. 컨슈머 그룹 격리 ──────────────────────────────────────────


class TestConsumerGroupIsolation:
    def test_strategy_specific_suffix(self):
        g, n = _consumer_ids_for("scalping_vwap")
        assert g == "trading-engine-scalping_vwap"
        assert n == "engine-1-scalping_vwap"

    def test_distinct_per_strategy(self):
        # 서로 다른 tick 전략은 컨슈머 그룹이 달라야 stream 분할 충돌이 없다.
        assert _consumer_ids_for("scalping_vwap") != _consumer_ids_for("daytrading")
