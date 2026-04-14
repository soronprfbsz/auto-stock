"""전략 추상 인터페이스"""

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class Signal:
    """매매 신호"""

    stock_code: str
    action: str  # buy | sell
    reason: str
    indicators: dict
    confidence: float = 0.0
    signal_names: list[str] | None = None
    ai_decision: str | None = None
    ai_reasoning: str | None = None
    evaluation_stage: str = "signal"
    signal_tier: str | None = None  # scalping: max | base | min


class StrategyBase(ABC):
    """매매 전략 Base"""

    @abstractmethod
    async def detect(self, stock_code: str, tick_data: dict, price_history: list[float]) -> Signal | None:
        """기술지표 검출만 수행 (AI 호출 없음) — 엔진이 품질·AI 게이트를 순서대로 적용"""
        ...
