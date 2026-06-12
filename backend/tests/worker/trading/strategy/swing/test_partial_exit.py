"""다단계 분할익절 순수 로직 테스트.

swing_ma20_pullback: +1/+2/+3% 각 원수량 25%씩 분할, 잔여 25%는 +5% 전량익절.
원수량 기준 매도량 계산과 재시작 시 완료 레벨 역산이 핵심(과매도 방지).
"""

from app.worker.trading.strategy.swing.partial_exit import (
    compute_partial_sell,
    partial_levels_done_from_sold,
)

# (+1%, 25%), (+2%, 25%), (+3%, 25%) — 잔여 25%는 take_profit(+5%)에서 전량
LEVELS = [(0.01, 0.25), (0.02, 0.25), (0.03, 0.25)]
TP = 0.05


class TestComputePartialSell:
    def test_below_first_level_no_sell(self):
        assert compute_partial_sell(0.005, LEVELS, 0, 100, 100, TP) is None

    def test_first_level_sells_quarter_of_original(self):
        # pnl +1.2% → 레벨1 도달, 원수량 100의 25% = 25주
        assert compute_partial_sell(0.012, LEVELS, 0, 100, 100, TP) == (25, 1)

    def test_second_level_only_sells_next_quarter(self):
        # 레벨1 이미 완료(done=1), 현재 75주. pnl +2.3% → 레벨2까지. 추가 25주(원수량 기준).
        assert compute_partial_sell(0.023, LEVELS, 1, 100, 75, TP) == (25, 2)

    def test_jump_qualifies_multiple_levels_at_once(self):
        # 직전 체크 +0.5%였다가 한 번에 +3.5% → done=0에서 레벨1·2·3 동시 충족, 75주 매도
        assert compute_partial_sell(0.035, LEVELS, 0, 100, 100, TP) == (75, 3)

    def test_at_or_above_take_profit_defers_to_full_exit(self):
        # +5% 이상은 전량익절 영역 → 분할 None(호출부가 전량 처리)
        assert compute_partial_sell(0.05, LEVELS, 0, 100, 100, TP) is None
        assert compute_partial_sell(0.08, LEVELS, 1, 100, 75, TP) is None

    def test_all_levels_done_no_further_partial(self):
        # done=3(레벨 전부 완료), 잔여 25주는 +5%까지 보유 → 분할 추가 없음
        assert compute_partial_sell(0.04, LEVELS, 3, 100, 25, TP) is None

    def test_clamps_to_current_quantity(self):
        # 소량 포지션: 원수량 2, 25%=0.5→round 0→max(1)=1주. 현재 2주라 1주 매도.
        result = compute_partial_sell(0.012, LEVELS, 0, 2, 2, TP)
        assert result is not None
        sell_qty, done = result
        assert sell_qty == 1 and done == 1

    def test_clamp_never_exceeds_current(self):
        # 점프로 75주 계산되지만 현재 10주뿐이면 10주로 클램프
        sell_qty, done = compute_partial_sell(0.035, LEVELS, 0, 100, 10, TP)
        assert sell_qty == 10 and done == 3

    def test_no_levels_returns_none(self):
        assert compute_partial_sell(0.05, [], 0, 100, 100, TP) is None

    def test_single_level_swing_style(self):
        # 형제 swing 전략: +6% 50% 단일 레벨 — 동일 함수로 동작
        single = [(0.06, 0.5)]
        assert compute_partial_sell(0.065, single, 0, 100, 100, 0.12) == (50, 1)
        assert compute_partial_sell(0.04, single, 0, 100, 100, 0.12) is None


class TestPartialLevelsDoneFromSold:
    def test_nothing_sold(self):
        assert partial_levels_done_from_sold(0, 100, LEVELS) == 0

    def test_one_quarter_sold_is_one_level(self):
        assert partial_levels_done_from_sold(25, 100, LEVELS) == 1

    def test_half_sold_is_two_levels(self):
        assert partial_levels_done_from_sold(50, 100, LEVELS) == 2

    def test_three_quarters_sold_is_three_levels(self):
        assert partial_levels_done_from_sold(75, 100, LEVELS) == 3

    def test_rounding_tolerance(self):
        # 24주(반올림 오차) 매도도 1레벨로 인식
        assert partial_levels_done_from_sold(24, 100, LEVELS) == 1

    def test_partial_between_levels_floors(self):
        # 40주(40%) 매도 → 레벨1(25%)만 완료, 레벨2(50%) 미달
        assert partial_levels_done_from_sold(40, 100, LEVELS) == 1

    def test_zero_original_safe(self):
        assert partial_levels_done_from_sold(10, 0, LEVELS) == 0

    def test_no_levels_safe(self):
        assert partial_levels_done_from_sold(50, 100, []) == 0
