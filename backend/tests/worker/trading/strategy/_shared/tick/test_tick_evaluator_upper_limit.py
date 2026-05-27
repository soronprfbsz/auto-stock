"""스캘핑 tick_evaluator 상한가 근접 차단 테스트.

한국 ±30% 일일 제한. 당일매매 전략이 상한가 부근에서 진입하면 추가
상승 여력이 사라져 기대값 음수. evaluate_with_reason 단계에서 차단.
"""

from app.worker.trading.strategy._shared.tick.tick_evaluator import TickEventEvaluator


def _feed_tick(evaluator: TickEventEvaluator, stock_code: str, price: int) -> None:
    """테스트용 가장 얇은 tick 주입 — evaluator 내부 tick_window 를 채운다."""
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


class TestUpperLimitGuard:
    def test_blocks_entry_when_change_pct_exceeds_max(self):
        """prev_close 10000, current 13000 → +30% 상한가. 기본 25% 임계 초과로 차단."""
        ev = TickEventEvaluator(min_signals=2)
        ev.update_prev_close("098460", 10000)
        _feed_tick(ev, "098460", 13000)  # +30%

        signal, reason, _ = ev.evaluate_with_reason("098460")

        assert signal is None
        assert "near_upper_limit" in reason

    def test_allows_entry_when_change_pct_below_max(self):
        """prev_close 10000, current 12000 → +20%. 기본 25% 임계 아래 → 이 게이트는 통과
        (이후 신호/품질 필터에서 별도 판정됨)."""
        ev = TickEventEvaluator(min_signals=2)
        ev.update_prev_close("098460", 10000)
        _feed_tick(ev, "098460", 12000)  # +20%

        _, reason, _ = ev.evaluate_with_reason("098460")

        # near_upper_limit 사유로는 탈락하지 않음 (다른 사유는 있을 수 있음)
        assert "near_upper_limit" not in reason

    def test_custom_max_change_pct_via_configure(self):
        """configure_screening 으로 max_change_pct 주입 가능."""
        ev = TickEventEvaluator(min_signals=2)
        ev.configure_screening(max_change_pct=15.0)  # 더 보수적인 15% 임계
        ev.update_prev_close("098460", 10000)
        _feed_tick(ev, "098460", 11600)  # +16%

        signal, reason, _ = ev.evaluate_with_reason("098460")

        assert signal is None
        assert "near_upper_limit" in reason

    def test_no_block_when_prev_close_missing(self):
        """prev_close 미확보 시 별도 no_prev_close 사유로 탈락하고
        상한가 체크는 시도되지 않아야 한다 (no_prev_close 가 먼저 잡힘)."""
        ev = TickEventEvaluator(min_signals=2)
        _feed_tick(ev, "098460", 13000)

        _, reason, _ = ev.evaluate_with_reason("098460")

        assert "no_prev_close" in reason
