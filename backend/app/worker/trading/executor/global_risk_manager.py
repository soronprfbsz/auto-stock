"""전략 간 통합 리스크 관리 — 자금 배분 + 합산 포지션 한도"""

import structlog

logger = structlog.get_logger()


class GlobalRiskManager:
    """계좌 전체 리스크 관리

    - 전략별 자금 배분 (capital_allocation_pct)
    - 종목별 합산 포지션 한도 (전 전략 합산)
    """

    def __init__(
        self,
        total_capital: int,
        allocations: dict[str, float] | None = None,
        max_single_stock_pct: float = 0.20,
    ) -> None:
        alloc = allocations or {}
        total_pct = sum(alloc.values())
        if total_pct > 1.001:
            raise ValueError(f"자금 배분 합계가 100%를 초과합니다: {total_pct:.1%}")
        self._total_capital = total_capital
        self._allocations = alloc
        self._max_single_stock_pct = max_single_stock_pct

    def get_allocated_capital(self, strategy_type: str) -> int:
        pct = self._allocations.get(strategy_type, 0.0)
        return int(self._total_capital * pct)

    def check_cross_strategy_limit(
        self,
        stock_code: str,
        new_order_amount: int,
        holdings_by_stock: dict[str, int],
    ) -> tuple[bool, str]:
        """종목별 합산 포지션이 계좌 전체 대비 max_single_stock_pct 이내인지 확인"""
        current_total = holdings_by_stock.get(stock_code, 0)
        after_total = current_total + new_order_amount
        limit = int(self._total_capital * self._max_single_stock_pct)

        if after_total > limit:
            return False, (
                f"합산 포지션 한도 초과: {stock_code} "
                f"{after_total:,}원 > {limit:,}원 ({self._max_single_stock_pct:.0%})"
            )
        return True, "OK"

    def update_total_capital(self, total_capital: int) -> None:
        self._total_capital = total_capital
