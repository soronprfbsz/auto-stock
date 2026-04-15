"""GlobalRiskManager 단위 테스트"""

import pytest

from app.worker.trading.executor.global_risk_manager import GlobalRiskManager


@pytest.fixture
def manager():
    allocations = {
        "scalping": 0.6,
        "swing": 0.4,
    }
    return GlobalRiskManager(
        total_capital=10_000_000,
        allocations=allocations,
        max_single_stock_pct=0.20,
    )


def test_get_allocated_capital(manager):
    assert manager.get_allocated_capital("scalping") == 6_000_000
    assert manager.get_allocated_capital("swing") == 4_000_000


def test_get_allocated_capital_unknown_strategy(manager):
    assert manager.get_allocated_capital("unknown") == 0


def test_check_cross_strategy_limit_under(manager):
    """합산 20% 미만이면 통과"""
    holdings_by_stock = {"005930": 1_000_000}
    is_ok, reason = manager.check_cross_strategy_limit(
        "005930", 500_000, holdings_by_stock,
    )
    assert is_ok


def test_check_cross_strategy_limit_over(manager):
    """합산 20% 초과면 차단"""
    holdings_by_stock = {"005930": 1_500_000}
    is_ok, reason = manager.check_cross_strategy_limit(
        "005930", 1_000_000, holdings_by_stock,
    )
    assert not is_ok
    assert "합산 포지션" in reason


def test_validate_allocations_sum():
    """배분 합계가 1.0 초과면 에러"""
    with pytest.raises(ValueError, match="100%"):
        GlobalRiskManager(
            total_capital=10_000_000,
            allocations={"a": 0.7, "b": 0.5},
        )


def test_update_total_capital(manager):
    manager.update_total_capital(20_000_000)
    assert manager.get_allocated_capital("scalping") == 12_000_000
