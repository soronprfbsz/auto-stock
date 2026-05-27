"""tick_evaluator 의 떨어지는 칼날 단독 차단 게이트 테스트.

2026-05-15 휴림로봇(090710) 사고 회귀 방지. day_downtrend AND 게이트는 시가 위에
있으면 통과하므로, drop_from_high 만 단독으로 N% 이상 빠진 종목을 차단하는 별도
게이트가 필요. 0(=비활성, 기본) / 양수 입력 시에도 비활성 동작.
"""

from app.worker.trading.strategy._shared.tick.tick_evaluator import TickEventEvaluator


def _feed_tick(evaluator: TickEventEvaluator, stock_code: str, price: int) -> None:
    evaluator.on_tick(
        stock_code,
        {
            "type": "tick",
            "current_price": price,
            "accumulated_volume": 1000,
            "accumulated_trade_value": price * 1000,
            "volume": 1000,
            "execution_strength": 150.0,
            "trade_sign": "1",
        },
    )


def _setup_humrim_like(ev: TickEventEvaluator) -> None:
    """휴림로봇 2026-05-15 14:17 시점 재현 — 시가 12,710 / 고가 14,690 / 현재 13,150."""
    ev.update_prev_close("090710", 12640)
    ev.update_day_avg_volume("090710", 50_000_000)
    ev._day_high["090710"] = 14690
    ev._day_open["090710"] = 12710.0
    _feed_tick(ev, "090710", 13150)


class TestFallingKnifeGate:
    def test_disabled_by_default_passes_below_high(self):
        """기본값 0 → 비활성. 고점 -10% 빠져도 falling_knife 사유로는 차단되지 않음."""
        ev = TickEventEvaluator(min_signals=2)
        _setup_humrim_like(ev)
        _, reason, _ = ev.evaluate_with_reason("090710")
        assert "falling_knife" not in reason

    def test_blocks_when_threshold_exceeded(self):
        """-7% 임계: drop_from_high=-10.48% 이면 단독 차단."""
        ev = TickEventEvaluator(min_signals=2, max_drop_from_high_single_pct=-0.07)
        _setup_humrim_like(ev)
        signal, reason, _ = ev.evaluate_with_reason("090710")
        assert signal is None
        assert "falling_knife" in reason

    def test_passes_within_threshold(self):
        """-7% 임계: drop_from_high=-3% 정도면 falling_knife 사유로는 통과."""
        ev = TickEventEvaluator(min_signals=2, max_drop_from_high_single_pct=-0.07)
        ev.update_prev_close("090710", 12640)
        ev.update_day_avg_volume("090710", 50_000_000)
        ev._day_high["090710"] = 14000
        ev._day_open["090710"] = 12710.0
        _feed_tick(ev, "090710", 13580)  # high 대비 -3%
        _, reason, _ = ev.evaluate_with_reason("090710")
        assert "falling_knife" not in reason

    def test_configure_can_enable_or_disable(self):
        """configure_screening 으로 런타임 활성/비활성 가능."""
        ev = TickEventEvaluator(min_signals=2)
        # 처음엔 비활성 → 통과
        _setup_humrim_like(ev)
        _, reason, _ = ev.evaluate_with_reason("090710")
        assert "falling_knife" not in reason
        # 활성화 → 다음 평가에서 차단
        ev.configure_screening(max_drop_from_high_single_pct=-0.07)
        _feed_tick(ev, "090710", 13150)
        _, reason, _ = ev.evaluate_with_reason("090710")
        assert "falling_knife" in reason

    def test_positive_value_is_treated_as_disabled(self):
        """양수가 들어오면 안전상 비활성. 잘못된 부호로 모든 진입을 막지 않도록."""
        ev = TickEventEvaluator(min_signals=2, max_drop_from_high_single_pct=0.05)
        _setup_humrim_like(ev)
        _, reason, _ = ev.evaluate_with_reason("090710")
        assert "falling_knife" not in reason
