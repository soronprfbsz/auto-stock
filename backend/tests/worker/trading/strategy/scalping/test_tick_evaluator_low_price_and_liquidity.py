"""스캘핑 tick_evaluator 저가주 및 실시간 유동성 필터 테스트.

운영 데이터(2026-05-04) 분석에서 식별된 두 약점 보완:
  - 저가주(예: 대창 1800원): 5원 호가 = 0.28%/tick → 시장가 슬리피지 누적
  - 저유동성(예: 대창 30~50 tick/min): 호가 갱신 멈춰 신호 측정 노이즈 큼

screener (StockScreener) 단계에서 1차 차단되지만, momentum_exception 우회 또는
스캔 폴링 사이의 일시 저유동성 구간을 tick 단계에서 한 번 더 거른다.
"""

from app.worker.trading.strategy.scalping.tick_evaluator import TickEventEvaluator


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

        signal, reason = ev.evaluate_with_reason("012800")

        assert signal is None
        assert "low_price" in reason

    def test_allows_above_min_price(self):
        """min_price=3000, 현재가 5000 → low_price 로는 탈락 안 함."""
        ev = TickEventEvaluator(min_signals=2, min_price=3000)
        ev.update_prev_close("018880", 4230)
        _feed_tick(ev, "018880", 5000)

        _, reason = ev.evaluate_with_reason("018880")

        assert "low_price" not in reason

    def test_disabled_when_min_price_zero(self):
        """min_price=0 (기본) — 저가주여도 이 게이트 통과 (다른 사유로 탈락 가능)."""
        ev = TickEventEvaluator(min_signals=2)  # min_price 미지정 → 0
        ev.update_prev_close("012800", 1650)
        _feed_tick(ev, "012800", 1800)

        _, reason = ev.evaluate_with_reason("012800")

        assert "low_price" not in reason

    def test_blacklist_set_after_block(self):
        """저가주 탈락 시 5분 블랙리스트 등록 — 짧은 시간 평가 반복 비용 절감."""
        ev = TickEventEvaluator(min_signals=2, min_price=3000)
        ev.update_prev_close("012800", 1650)
        _feed_tick(ev, "012800", 2500)
        ev.evaluate_with_reason("012800")

        # 두 번째 호출은 블랙리스트로 빠르게 탈락
        _, reason2 = ev.evaluate_with_reason("012800")
        assert "blacklisted" in reason2

    def test_configure_screening_min_price(self):
        """configure_screening 으로 min_price 런타임 주입 가능."""
        ev = TickEventEvaluator(min_signals=2)
        ev.configure_screening(min_price=3000)
        ev.update_prev_close("012800", 1650)
        _feed_tick(ev, "012800", 1800)

        _, reason = ev.evaluate_with_reason("012800")

        assert "low_price" in reason


class TestMinTickRateFilter:
    def test_blocks_low_tick_rate(self):
        """min_tick_rate_per_min=60, 단일 tick (60s 내 1틱) → 탈락."""
        ev = TickEventEvaluator(min_signals=2, min_tick_rate_per_min=60)
        ev.update_prev_close("012800", 1650)
        _feed_tick(ev, "012800", 1800)

        signal, reason = ev.evaluate_with_reason("012800")

        assert signal is None
        assert "low_tick_rate" in reason

    def test_allows_when_disabled(self):
        """min_tick_rate_per_min=0 (기본) — 저유동성도 이 게이트 통과."""
        ev = TickEventEvaluator(min_signals=2)  # 미지정 → 0
        ev.update_prev_close("012800", 1650)
        _feed_tick(ev, "012800", 1800)

        _, reason = ev.evaluate_with_reason("012800")

        assert "low_tick_rate" not in reason

    def test_allows_when_enough_ticks(self):
        """충분한 틱 (60s 내 100틱) → low_tick_rate 로는 탈락 안 함."""
        ev = TickEventEvaluator(min_signals=2, min_tick_rate_per_min=60)
        ev.update_prev_close("018880", 4230)
        for _ in range(100):
            _feed_tick(ev, "018880", 4500)

        _, reason = ev.evaluate_with_reason("018880")

        assert "low_tick_rate" not in reason

    def test_blacklist_set_for_one_minute(self):
        """저유동성 탈락 시 1분 블랙리스트 — 활성화되면 자동 재평가."""
        ev = TickEventEvaluator(min_signals=2, min_tick_rate_per_min=60)
        ev.update_prev_close("012800", 4500)
        _feed_tick(ev, "012800", 4500)
        ev.evaluate_with_reason("012800")

        _, reason2 = ev.evaluate_with_reason("012800")
        assert "blacklisted" in reason2

    def test_configure_screening_tick_rate(self):
        """configure_screening 으로 min_tick_rate_per_min 런타임 주입 가능."""
        ev = TickEventEvaluator(min_signals=2)
        ev.configure_screening(min_tick_rate_per_min=60)
        ev.update_prev_close("018880", 4230)
        _feed_tick(ev, "018880", 4500)

        _, reason = ev.evaluate_with_reason("018880")

        assert "low_tick_rate" in reason


class TestMaxTickSizePctFilter:
    """호가단위 비율(tick/price) 차단 — 호가 점프 직후 종목."""

    def test_blocks_at_threshold_50000(self):
        """50,000원 + 100원 호가 = 0.20% → 0.20% 임계 도달 → 차단."""
        ev = TickEventEvaluator(min_signals=2, max_tick_size_pct=0.002)  # 0.20%
        ev.update_prev_close("000123", 47000)
        _feed_tick(ev, "000123", 50000)

        signal, reason = ev.evaluate_with_reason("000123")

        assert signal is None
        assert "high_tick_pct" in reason

    def test_blocks_at_threshold_5000_boundary(self):
        """5,000원 + 10원 호가 = 0.20% → 차단 (호가 점프 직후)."""
        ev = TickEventEvaluator(min_signals=2, max_tick_size_pct=0.002)
        ev.update_prev_close("000456", 4700)
        _feed_tick(ev, "000456", 5000)

        _, reason = ev.evaluate_with_reason("000456")

        assert "high_tick_pct" in reason

    def test_blocks_2000_boundary(self):
        """2,000원 + 5원 호가 = 0.25% → 차단 (호가 점프 직후)."""
        ev = TickEventEvaluator(min_signals=2, max_tick_size_pct=0.002)
        ev.update_prev_close("000789", 1900)
        _feed_tick(ev, "000789", 2000)

        _, reason = ev.evaluate_with_reason("000789")

        assert "high_tick_pct" in reason

    def test_allows_above_boundary_67000(self):
        """67,000원 + 100원 호가 = 0.149% < 0.20% → 통과 (다른 사유는 가능)."""
        ev = TickEventEvaluator(min_signals=2, max_tick_size_pct=0.002)
        ev.update_prev_close("000999", 64000)
        _feed_tick(ev, "000999", 67000)

        _, reason = ev.evaluate_with_reason("000999")

        assert "high_tick_pct" not in reason

    def test_allows_low_price_with_1won_tick(self):
        """1,800원 + 1원 호가 = 0.056% → tick_size_pct 만으로는 통과 (min_price 가 별도 차단).

        이 테스트는 max_tick_size_pct 만 활성화한 케이스. 실 운영에선 min_price=3000
        과 함께 이중 보호로 1,800원 종목도 차단됨.
        """
        ev = TickEventEvaluator(min_signals=2, max_tick_size_pct=0.002)
        ev.update_prev_close("012800", 1650)
        _feed_tick(ev, "012800", 1800)

        _, reason = ev.evaluate_with_reason("012800")

        assert "high_tick_pct" not in reason

    def test_disabled_when_zero(self):
        """max_tick_size_pct=0 (기본) — 호가비율 게이트 비활성, 다른 사유로만 평가."""
        ev = TickEventEvaluator(min_signals=2)  # 미지정 → 0.0
        ev.update_prev_close("000123", 47000)
        _feed_tick(ev, "000123", 50000)

        _, reason = ev.evaluate_with_reason("000123")

        assert "high_tick_pct" not in reason

    def test_blacklist_set_after_block(self):
        """차단 시 5분 블랙리스트 등록 — 가격 변동 가능성 있어 5분 후 자동 재평가."""
        ev = TickEventEvaluator(min_signals=2, max_tick_size_pct=0.002)
        ev.update_prev_close("000123", 47000)
        _feed_tick(ev, "000123", 50000)
        ev.evaluate_with_reason("000123")

        _, reason2 = ev.evaluate_with_reason("000123")
        assert "blacklisted" in reason2

    def test_configure_screening_max_tick_size_pct(self):
        """configure_screening 으로 런타임 주입."""
        ev = TickEventEvaluator(min_signals=2)
        ev.configure_screening(max_tick_size_pct=0.002)
        ev.update_prev_close("000123", 47000)
        _feed_tick(ev, "000123", 50000)

        _, reason = ev.evaluate_with_reason("000123")

        assert "high_tick_pct" in reason

    def test_threshold_below_blocks_more(self):
        """0.15% 임계는 0.20% 보다 더 많이 차단 (67000원 0.149% 도 통과로 변경 → 차단 안 됨, 그러나 50000원 0.20% 는 둘 다 차단)."""
        # 0.15% 임계 — 67,000원 (0.149%) 통과
        ev_strict = TickEventEvaluator(min_signals=2, max_tick_size_pct=0.0015)
        ev_strict.update_prev_close("000999", 64000)
        _feed_tick(ev_strict, "000999", 67000)
        _, reason_strict = ev_strict.evaluate_with_reason("000999")
        assert "high_tick_pct" not in reason_strict

        # 0.15% 임계 — 70,000원 (0.143%) 통과
        ev_strict2 = TickEventEvaluator(min_signals=2, max_tick_size_pct=0.0015)
        ev_strict2.update_prev_close("000111", 67000)
        _feed_tick(ev_strict2, "000111", 70000)
        _, reason_strict2 = ev_strict2.evaluate_with_reason("000111")
        assert "high_tick_pct" not in reason_strict2

        # 0.15% 임계 — 60,000원 (100원/60000=0.167%) 차단
        ev_strict3 = TickEventEvaluator(min_signals=2, max_tick_size_pct=0.0015)
        ev_strict3.update_prev_close("000222", 57000)
        _feed_tick(ev_strict3, "000222", 60000)
        _, reason_strict3 = ev_strict3.evaluate_with_reason("000222")
        assert "high_tick_pct" in reason_strict3
