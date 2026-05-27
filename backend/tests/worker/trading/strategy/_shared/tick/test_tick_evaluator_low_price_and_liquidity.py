"""스캘핑 tick_evaluator 저가주 및 실시간 유동성 필터 테스트.

운영 데이터(2026-05-04) 분석에서 식별된 두 약점 보완:
  - 저가주(예: 대창 1800원): 5원 호가 = 0.28%/tick → 시장가 슬리피지 누적
  - 저유동성(예: 대창 30~50 tick/min): 호가 갱신 멈춰 신호 측정 노이즈 큼

screener (StockScreener) 단계에서 1차 차단되지만, momentum_exception 우회 또는
스캔 폴링 사이의 일시 저유동성 구간을 tick 단계에서 한 번 더 거른다.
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


class TestMinPriceFilter:
    def test_blocks_below_min_price(self):
        """min_price=3000, 현재가 2500 → low_price 사유로 탈락."""
        ev = TickEventEvaluator(min_signals=2, min_price=3000)
        ev.update_prev_close("012800", 1650)
        _feed_tick(ev, "012800", 2500)

        signal, reason, _ = ev.evaluate_with_reason("012800")

        assert signal is None
        assert "low_price" in reason

    def test_allows_above_min_price(self):
        """min_price=3000, 현재가 5000 → low_price 로는 탈락 안 함."""
        ev = TickEventEvaluator(min_signals=2, min_price=3000)
        ev.update_prev_close("018880", 4230)
        _feed_tick(ev, "018880", 5000)

        _, reason, _ = ev.evaluate_with_reason("018880")

        assert "low_price" not in reason

    def test_disabled_when_min_price_zero(self):
        """min_price=0 (기본) — 저가주여도 이 게이트 통과 (다른 사유로 탈락 가능)."""
        ev = TickEventEvaluator(min_signals=2)  # min_price 미지정 → 0
        ev.update_prev_close("012800", 1650)
        _feed_tick(ev, "012800", 1800)

        _, reason, _ = ev.evaluate_with_reason("012800")

        assert "low_price" not in reason

    def test_blacklist_set_after_block(self):
        """저가주 탈락 시 5분 블랙리스트 등록 — 짧은 시간 평가 반복 비용 절감."""
        ev = TickEventEvaluator(min_signals=2, min_price=3000)
        ev.update_prev_close("012800", 1650)
        _feed_tick(ev, "012800", 2500)
        ev.evaluate_with_reason("012800")

        # 두 번째 호출은 블랙리스트로 빠르게 탈락
        _, reason2, _ = ev.evaluate_with_reason("012800")
        assert "blacklisted" in reason2

    def test_configure_screening_min_price(self):
        """configure_screening 으로 min_price 런타임 주입 가능."""
        ev = TickEventEvaluator(min_signals=2)
        ev.configure_screening(min_price=3000)
        ev.update_prev_close("012800", 1650)
        _feed_tick(ev, "012800", 1800)

        _, reason, _ = ev.evaluate_with_reason("012800")

        assert "low_price" in reason


class TestMinTickRateFilter:
    def test_blocks_low_tick_rate(self):
        """min_tick_rate_per_min=60, 단일 tick (60s 내 1틱) → 탈락."""
        ev = TickEventEvaluator(min_signals=2, min_tick_rate_per_min=60)
        ev.update_prev_close("012800", 1650)
        _feed_tick(ev, "012800", 1800)

        signal, reason, _ = ev.evaluate_with_reason("012800")

        assert signal is None
        assert "low_tick_rate" in reason

    def test_allows_when_disabled(self):
        """min_tick_rate_per_min=0 (기본) — 저유동성도 이 게이트 통과."""
        ev = TickEventEvaluator(min_signals=2)  # 미지정 → 0
        ev.update_prev_close("012800", 1650)
        _feed_tick(ev, "012800", 1800)

        _, reason, _ = ev.evaluate_with_reason("012800")

        assert "low_tick_rate" not in reason

    def test_allows_when_enough_ticks(self):
        """충분한 틱 (60s 내 100틱) → low_tick_rate 로는 탈락 안 함."""
        ev = TickEventEvaluator(min_signals=2, min_tick_rate_per_min=60)
        ev.update_prev_close("018880", 4230)
        for _ in range(100):
            _feed_tick(ev, "018880", 4500)

        _, reason, _ = ev.evaluate_with_reason("018880")

        assert "low_tick_rate" not in reason

    def test_blacklist_set_for_one_minute(self):
        """저유동성 탈락 시 1분 블랙리스트 — 활성화되면 자동 재평가."""
        ev = TickEventEvaluator(min_signals=2, min_tick_rate_per_min=60)
        ev.update_prev_close("012800", 4500)
        _feed_tick(ev, "012800", 4500)
        ev.evaluate_with_reason("012800")

        _, reason2, _ = ev.evaluate_with_reason("012800")
        assert "blacklisted" in reason2

    def test_configure_screening_tick_rate(self):
        """configure_screening 으로 min_tick_rate_per_min 런타임 주입 가능."""
        ev = TickEventEvaluator(min_signals=2)
        ev.configure_screening(min_tick_rate_per_min=60)
        ev.update_prev_close("018880", 4230)
        _feed_tick(ev, "018880", 4500)

        _, reason, _ = ev.evaluate_with_reason("018880")

        assert "low_tick_rate" in reason
