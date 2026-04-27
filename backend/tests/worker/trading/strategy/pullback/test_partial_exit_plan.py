"""pullback 누적 분할익절 계획(`compute_partial_exit_plan`) 단위 테스트.

옵션 B (2026-04-27): 한 호출에서 done_level부터 시작해 pnl이 도달한 최고 단계까지
한 번에 처리. 시초가 갭으로 +5% 임계를 한참 넘기면 1~2분 단계별 매도가 아닌
즉시 잔여 전량 매도가 되도록.
"""

from app.worker.trading.strategy.pullback.engine import compute_partial_exit_plan

LEVELS = [(0.02, 0.33), (0.04, 0.33), (0.05, 1.0)]


def test_no_level_reached_returns_zero():
    sell_qty, last_reached, next_done = compute_partial_exit_plan(
        quantity=224, pnl_pct=0.01, levels=LEVELS, done_level=0
    )
    assert sell_qty == 0
    assert next_done == 0


def test_first_level_only():
    sell_qty, last_reached, next_done = compute_partial_exit_plan(
        quantity=224, pnl_pct=0.025, levels=LEVELS, done_level=0
    )
    assert sell_qty == int(224 * 0.33)  # 73
    assert last_reached == 0
    assert next_done == 1


def test_two_levels_at_once_uses_cumulative_ratio():
    """+4.5% 도달 시 1·2단계 동시 → 누적 ratio 0.66 매도."""
    sell_qty, last_reached, next_done = compute_partial_exit_plan(
        quantity=224, pnl_pct=0.045, levels=LEVELS, done_level=0
    )
    assert sell_qty == int(224 * 0.66)  # 147
    assert last_reached == 1
    assert next_done == 2


def test_last_level_reached_sells_remaining_in_full():
    """+10.6% (시초가 갭) 도달 시 모든 단계 동시 → 잔여 전량."""
    sell_qty, last_reached, next_done = compute_partial_exit_plan(
        quantity=224, pnl_pct=0.106, levels=LEVELS, done_level=0
    )
    assert sell_qty == 224  # 잔여 전량
    assert last_reached == 2
    assert next_done == 3


def test_partial_progress_then_jump_to_last():
    """이미 1단계 매도 완료 + 시초가 갭 → 잔여 전량 매도."""
    sell_qty, last_reached, next_done = compute_partial_exit_plan(
        quantity=150, pnl_pct=0.106, levels=LEVELS, done_level=1
    )
    assert sell_qty == 150
    assert last_reached == 2
    assert next_done == 3


def test_partial_progress_intermediate_only():
    """1단계 완료 + 현재 +4.5% → 2단계만 33% 추가."""
    sell_qty, last_reached, next_done = compute_partial_exit_plan(
        quantity=150, pnl_pct=0.045, levels=LEVELS, done_level=1
    )
    assert sell_qty == int(150 * 0.33)  # 49
    assert last_reached == 1
    assert next_done == 2


def test_already_done_returns_zero():
    """모든 단계 완료 후 호출은 매도 없음."""
    sell_qty, last_reached, next_done = compute_partial_exit_plan(quantity=0, pnl_pct=0.20, levels=LEVELS, done_level=3)
    assert sell_qty == 0
    assert next_done == 3


def test_sell_qty_capped_at_available_quantity():
    """누적 ratio가 1.0 근접해도 sell_qty는 보유량을 넘지 않음."""
    levels_high = [(0.02, 0.6), (0.04, 0.6)]  # 합 1.2
    sell_qty, last_reached, next_done = compute_partial_exit_plan(
        quantity=100, pnl_pct=0.05, levels=levels_high, done_level=0
    )
    assert sell_qty == 100  # 마지막 단계 도달이므로 잔여 전량
    assert last_reached == 1
    assert next_done == 2
