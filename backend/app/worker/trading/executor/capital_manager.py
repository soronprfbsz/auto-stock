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
