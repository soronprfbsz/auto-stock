"""scalping_morning 전략 신규 게이트 단위·통합 테스트.

검증 대상 (모두 config-gated, 기본값=현행이라 기존 scalping 동작 불변):
  1. range_bottom_threshold 주입 (코드 상수 0.4 → config 0.25)
  2. 오전 한정 진입창 (max_entry_hhmm)
  3. VWAP 회귀 진입 (S2 분기) + below_vwap 게이트 비모순
  4. 컨슈머 그룹 strategy_type별 격리
"""

from datetime import datetime

from app.common.market.timezone import KST
from app.worker.trading.strategy.scalping.candle import Candle
from app.worker.trading.strategy.scalping.engine import _consumer_ids_for
from app.worker.trading.strategy.scalping.tick_evaluator import (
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


# ── 2. 오전 한정 진입창 ──────────────────────────────────────────


class TestAfterMorningHelper:
    def test_disabled_when_zero(self):
        assert _is_after_morning(1400, 0) is False
        assert _is_after_morning(900, 0) is False

    def test_blocks_at_or_after_max(self):
        assert _is_after_morning(1000, 1000) is True
        assert _is_after_morning(1030, 1000) is True

    def test_passes_before_max(self):
        assert _is_after_morning(959, 1000) is False
        assert _is_after_morning(900, 1000) is False


class TestMaxEntryHhmmConfig:
    def test_default_off(self):
        assert TickEventEvaluator()._max_entry_hhmm == 0

    def test_configure(self):
        ev = TickEventEvaluator()
        ev.configure_screening(max_entry_hhmm=1000)
        assert ev._max_entry_hhmm == 1000


# ── 3. VWAP 회귀 진입 ────────────────────────────────────────────


class TestVwapReversionConfig:
    def test_defaults_off(self):
        ev = TickEventEvaluator()
        assert ev._vwap_reversion_enabled is False
        assert ev._vwap_reversion_max_gap_pct == 0.0

    def test_configure(self):
        ev = TickEventEvaluator()
        ev.configure_screening(vwap_reversion_enabled=True, vwap_reversion_max_gap_pct=0.0)
        assert ev._vwap_reversion_enabled is True


class TestVwapReversionEntry:
    """현재가가 당일 VWAP 이하 + range_bottom 아님 → S2 진입 (config on일 때만)."""

    def _setup(self, ev: TickEventEvaluator, code: str, *, vwap: int, current: int) -> None:
        # 시장리더/추세 게이트 통과용 환경.
        ev.update_prev_close(code, 9_900)
        ev.update_day_avg_volume(code, 1_000_000)
        ev._day_high[code] = 10_300
        ev._day_open[code] = 9_950.0
        ev.update_minute_candles(code, _bullish_candles(15))
        # range 상단(position 높음)으로 둬서 range_bottom 미충족 → S2만으로 진입 검증.
        for _ in range(10):
            _feed_tick(ev, code, current - 60)  # 낮은가 다수 → range_low
        _feed_tick(ev, code, current + 5)  # range_high
        _feed_tick(ev, code, current)  # current (상단 근처)
        # 당일 VWAP 직접 주입 (intraday cum) → intraday_vwap()=vwap
        ev._intraday_cum_volume[code] = 1000
        ev._intraday_cum_value[code] = float(vwap * 1000)

    def test_disabled_no_vwap_entry(self):
        """기본(off): 현재가 ≤ VWAP이어도 range_bottom 아니면 진입 안 함 (현행 동작)."""
        ev = TickEventEvaluator(min_day_high_change_pct=0.0)
        self._setup(ev, "000010", vwap=10_050, current=10_000)
        event, reason, details = ev.evaluate_with_reason("000010")
        assert event is None
        assert "no_range_bottom" in reason

    def test_enabled_price_below_vwap_enters_without_confirm(self):
        ev = TickEventEvaluator(
            min_day_high_change_pct=0.0,
            vwap_reversion_enabled=True,
            vwap_reversion_max_gap_pct=0.0,
        )
        self._setup(ev, "000011", vwap=10_050, current=10_000)  # current < vwap
        event, reason, details = ev.evaluate_with_reason("000011")
        assert event is not None, f"S2 진입해야 하지만 탈락: {reason}"
        assert "vwap_reversion_entry" in event.signals
        assert details is not None and details.get("vwap_day_gap") is not None

    def test_enabled_price_above_vwap_no_entry(self):
        ev = TickEventEvaluator(
            min_day_high_change_pct=0.0,
            vwap_reversion_enabled=True,
            vwap_reversion_max_gap_pct=0.0,
        )
        # current > vwap → S2 미충족. range_bottom도 아님 → 탈락.
        self._setup(ev, "000012", vwap=9_960, current=10_000)
        event, reason, details = ev.evaluate_with_reason("000012")
        assert event is None
        assert "no_range_bottom" in reason

    def test_below_vwap_gate_blocks_before_reversion(self):
        """현재가가 VWAP -0.8% 미만이면 below_vwap 게이트가 먼저 차단 (모순 없음)."""
        ev = TickEventEvaluator(
            min_day_high_change_pct=0.0,
            vwap_reversion_enabled=True,
            vwap_reversion_max_gap_pct=0.0,
        )
        # current=10000, vwap=10120 → gap=-1.19% < -0.8% → below_vwap 차단
        self._setup(ev, "000013", vwap=10_120, current=10_000)
        event, reason, details = ev.evaluate_with_reason("000013")
        assert event is None
        assert "below_vwap" in reason


# ── 4. 컨슈머 그룹 격리 ──────────────────────────────────────────


class TestConsumerGroupIsolation:
    def test_scalping_unchanged(self):
        assert _consumer_ids_for("scalping") == ("trading-engine", "engine-1")

    def test_scalping_morning_distinct(self):
        g, n = _consumer_ids_for("scalping_morning")
        assert g == "trading-engine-scalping_morning"
        assert n == "engine-1-scalping_morning"
        # scalping과 달라야 틱 분할 충돌 없음
        assert (g, n) != _consumer_ids_for("scalping")
