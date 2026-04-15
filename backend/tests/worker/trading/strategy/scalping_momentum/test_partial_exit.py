"""PartialExitManager 상태 머신 전이 테스트."""

from app.worker.trading.exit.schema import PartialLevel
from app.worker.trading.strategy.scalping_momentum.partial_exit import (
    PartialExitManager,
    PartialStage,
)


def _make_manager() -> PartialExitManager:
    return PartialExitManager(
        levels=[
            PartialLevel(pct=0.008, sell_ratio=0.5),
            PartialLevel(pct=0.015, sell_ratio=0.3),
        ],
        trailing_pct=-0.005,
    )


def test_record_entry_starts_at_none():
    mgr = _make_manager()
    mgr.record_entry("005930", buy_price=1000.0, quantity=100)
    assert mgr.get_stage("005930") == PartialStage.NONE


def test_stage1_triggers_at_0_8_percent():
    mgr = _make_manager()
    mgr.record_entry("005930", buy_price=1000.0, quantity=100)

    # +0.79% 미달
    assert mgr.next_exit_signal("005930", 1007.9) is None
    # +0.8% 도달
    sig = mgr.next_exit_signal("005930", 1008.0)
    assert sig is not None
    assert sig.reason == "partial_tp_1"
    assert sig.sell_ratio == 0.5


def test_stage2_triggers_after_stage1_at_1_5_percent():
    mgr = _make_manager()
    mgr.record_entry("005930", buy_price=1000.0, quantity=100)
    mgr.mark_stage1_done("005930")

    assert mgr.next_exit_signal("005930", 1014.0) is None
    sig = mgr.next_exit_signal("005930", 1015.0)
    assert sig is not None
    assert sig.reason == "partial_tp_2"
    assert sig.sell_ratio == 0.3


def test_trailing_stop_after_stage2_on_0_5_percent_drop_from_high():
    mgr = _make_manager()
    mgr.record_entry("005930", buy_price=1000.0, quantity=100)
    mgr.mark_stage1_done("005930")
    mgr.mark_stage2_done("005930")

    mgr.update_price("005930", 1020.0)  # 고점 갱신
    mgr.update_price("005930", 1025.0)  # 고점 갱신

    # 1025 × (1 - 0.005) = 1019.875. 1019.0 ≤ 1019.875 → trail
    sig = mgr.next_exit_signal("005930", 1019.0)
    assert sig is not None
    assert sig.reason == "trailing_stop"
    assert sig.sell_ratio == 1.0


def test_trailing_not_triggered_while_price_holds_near_high():
    mgr = _make_manager()
    mgr.record_entry("005930", buy_price=1000.0, quantity=100)
    mgr.mark_stage1_done("005930")
    mgr.mark_stage2_done("005930")
    mgr.update_price("005930", 1025.0)

    # 1020 > 1019.875 → 아직 트레일 미발동
    assert mgr.next_exit_signal("005930", 1020.0) is None


def test_clear_removes_position():
    mgr = _make_manager()
    mgr.record_entry("005930", buy_price=1000.0, quantity=100)
    mgr.clear("005930")
    assert mgr.get_stage("005930") == PartialStage.NONE
    # 지운 뒤 신호 없음
    assert mgr.next_exit_signal("005930", 1020.0) is None


def test_requires_two_levels():
    import pytest

    with pytest.raises(ValueError):
        PartialExitManager(levels=[PartialLevel(pct=0.008, sell_ratio=0.5)], trailing_pct=-0.005)
