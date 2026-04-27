"""pullback 분할 익절 레벨 형식 단위 테스트.

화면 표시(`exit_rules.partial_take_profit.levels`)의 sell_ratio가 코드에서 사용되도록
`partial_exit_levels`을 `(pct, sell_ratio)` 튜플 리스트 형식으로 통합 (2026-04-27).
"""

from app.worker.trading.strategy.pullback.engine import _DEFAULTS


def test_default_partial_exit_levels_are_pct_ratio_tuples():
    levels = _DEFAULTS["partial_exit_levels"]
    assert isinstance(levels, list)
    assert len(levels) == 3
    for lv in levels:
        assert isinstance(lv, tuple)
        assert len(lv) == 2


def test_default_partial_exit_pct_progression():
    levels = _DEFAULTS["partial_exit_levels"]
    pcts = [lv[0] for lv in levels]
    assert pcts == [0.02, 0.04, 0.05]


def test_default_partial_exit_last_level_takes_remaining():
    """마지막 단계의 sell_ratio는 1.0 — 코드는 이 단계에서 잔여 전량 매도."""
    levels = _DEFAULTS["partial_exit_levels"]
    assert levels[-1][1] == 1.0


def test_default_partial_exit_intermediate_ratios_within_range():
    """중간 단계의 sell_ratio는 (0, 1] 범위."""
    levels = _DEFAULTS["partial_exit_levels"]
    for pct, ratio in levels[:-1]:
        assert 0.0 < ratio <= 1.0
