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
    async def evaluate(self, stock_code: str, tick_data: dict, price_history: list[float]) -> Signal | None:
        """틱 데이터 + 과거 가격으로 매매 신호 판단"""
        ...
