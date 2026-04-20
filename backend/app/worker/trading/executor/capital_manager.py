"""중앙 집중형 자금 관리 — 전략별 배분 + 수량 계산 + 로컬 차감 추적"""

import structlog

from app.external.kis.domestic_stock import KisDomesticStock

logger = structlog.get_logger()


class CapitalManager:
    """전략별 매수 가용자금 및 수량 계산을 중앙 관리

    장 시작 시 KIS API로 예수금을 조회하고,
    이후 매수/매도 체결 시 로컬에서 사용금액을 차감/복원한다.
    """

    def __init__(self, kis_client: KisDomesticStock, allocations: dict[str, float]) -> None:
        self._kis = kis_client
        self._allocations = allocations
        self._total_available: int = 0
        self._used: dict[str, int] = {}

    async def initialize(self) -> None:
        """KIS API로 예수금 조회하여 초기화. 실패 시 예외 전파."""
        balance = await self._kis.get_balance()
        self._total_available = balance.deposit
        self._used = {strategy: 0 for strategy in self._allocations}
        logger.info(
            "자금 관리 초기화 완료",
            deposit=self._total_available,
            allocations=self._allocations,
        )

    @property
    def total_available(self) -> int:
        return self._total_available

    def get_allocated_capital(self, strategy: str) -> int:
        """전략의 총 배분금액"""
        pct = self._allocations.get(strategy, 0.0)
        return int(self._total_available * pct)

    def get_remaining_capital(self, strategy: str) -> int:
        """전략의 잔여 가용금액 (배분금 - 사용 중)"""
        return self.get_allocated_capital(strategy) - self._used.get(strategy, 0)

    def calculate_quantity(self, strategy: str, current_price: int, position_ratio: float) -> int:
        """매수 수량 계산: 잔여금 × position_ratio / 현재가"""
        remaining = self.get_remaining_capital(strategy)
        invest_amount = int(remaining * position_ratio)
        if invest_amount < current_price:
            return 0
        return invest_amount // current_price

    def allocate_batch(
        self,
        strategy: str,
        candidates: list[tuple[str, float]],
    ) -> dict[str, int]:
        """선정된 종목 전체에 점수 기반 정규화 비율로 전략자본을 일괄 배분.

        기존 `remaining × ratio` 순차 방식은 종목 수 증가 시 뒤쪽 투입액이 급감해
        max_holdings 까지 매수하지 못하는 구조적 문제가 있다. 이 메서드는 스캔 직후
        한 번만 호출해 각 종목에 **고정 금액**을 미리 할당한다 → 항상 전략자본 100%
        사용 + 선정된 모든 종목 매수 가능.

        Args:
            strategy: 전략명
            candidates: [(stock_code, tier_weight), ...]
                        tier_weight = 점수 기반 0.3 / 0.4 / 0.5 등

        Returns:
            {stock_code: allocated_amount (원)} — 합계는 전략자본
        """
        if not candidates:
            return {}
        total_capital = self.get_allocated_capital(strategy)
        if total_capital <= 0:
            return {code: 0 for code, _ in candidates}
        total_weight = sum(max(0.0, w) for _, w in candidates)
        if total_weight <= 0:
            # 모든 가중치가 0 또는 음수 → 균등 분배 fallback
            per = total_capital // len(candidates)
            return {code: per for code, _ in candidates}
        allocations: dict[str, int] = {}
        for code, weight in candidates:
            norm = max(0.0, weight) / total_weight
            allocations[code] = int(total_capital * norm)
        logger.info(
            "자금 배치 배분",
            strategy=strategy,
            capital=total_capital,
            candidates=len(candidates),
            allocations={k: f"{v:,}" for k, v in allocations.items()},
        )
        return allocations

    def calculate_slot_quantity(
        self,
        strategy: str,
        current_price: int,
        current_holdings: int,
        max_holdings: int,
    ) -> tuple[int, int]:
        """실시간 전략용 — 잔여 자본을 남은 슬롯 수로 나눠 1회 매수 수량 계산.

        `remaining × fixed_ratio` 방식은 마지막 슬롯까지 100% 사용 못 함.
        이 메서드는 `남은 슬롯당 균등 배분`으로 max_holdings 도달 시 100% 사용.

        Args:
            strategy: 전략명
            current_price: 현재 주가
            current_holdings: 해당 전략의 현재 보유 종목 수
            max_holdings: 최대 동시 보유 종목 수

        Returns:
            (quantity, allocation_amount) — 수량, 할당 금액 원.
        """
        if max_holdings <= 0 or current_price <= 0:
            return 0, 0
        remaining_slots = max(1, max_holdings - current_holdings)
        remaining = self.get_remaining_capital(strategy)
        if remaining <= 0:
            return 0, 0
        allocation = remaining // remaining_slots
        if allocation < current_price:
            return 0, allocation
        return allocation // current_price, allocation

    def calculate_quantity_by_tier(self, strategy: str, current_price: int, signal_tier: str | None) -> int:
        """Tier 기반 매수 수량 계산 (scalping)

        Args:
            strategy: 전략명
            current_price: 현재 주가
            signal_tier: "max" (50%) | "base" (35%) | "min" (25%)

        Returns:
            int: 매수 수량 (최소 주문단위 1주)
        """
        tier_ratios = {
            "max": 0.50,  # 강력한 신호: 배분금의 50% 사용
            "base": 0.35,  # 중간 신호: 배분금의 35% 사용
            "min": 0.25,  # 약한 신호: 배분금의 25% 사용
        }
        position_ratio = tier_ratios.get(signal_tier, 0.25)
        return self.calculate_quantity(strategy, current_price, position_ratio)

    def reserve(self, strategy: str, amount: int) -> None:
        """매수 체결 후 사용금액 차감"""
        self._used[strategy] = self._used.get(strategy, 0) + amount
        logger.debug("자금 차감", strategy=strategy, amount=amount, remaining=self.get_remaining_capital(strategy))

    def release(self, strategy: str, amount: int) -> None:
        """매도 체결 후 사용금액 복원"""
        self._used[strategy] = max(0, self._used.get(strategy, 0) - amount)
        logger.debug("자금 복원", strategy=strategy, amount=amount, remaining=self.get_remaining_capital(strategy))
