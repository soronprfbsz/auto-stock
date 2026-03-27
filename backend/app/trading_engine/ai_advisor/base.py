"""AI Advisor 추상 인터페이스 + Fallback"""

from abc import ABC, abstractmethod
from dataclasses import dataclass

import structlog

logger = structlog.get_logger()


@dataclass
class AiDecisionResult:
    """AI 판단 결과 (Structured Output)"""
    decision: str  # buy | sell | hold
    confidence: float  # 0.0 ~ 1.0
    reasoning: str  # 판단 근거


class AiAdvisorBase(ABC):
    """AI 판단 추상 클래스"""

    @abstractmethod
    async def advise(
        self,
        stock_code: str,
        indicators: dict,
        trading_rules: list[dict],
        recent_trades: list[dict] | None = None,
    ) -> AiDecisionResult:
        """매매 판단 요청"""
        ...

    async def safe_advise(
        self,
        stock_code: str,
        indicators: dict,
        trading_rules: list[dict],
        recent_trades: list[dict] | None = None,
    ) -> AiDecisionResult:
        """장애 시 hold를 반환하는 안전한 판단"""
        try:
            return await self.advise(stock_code, indicators, trading_rules, recent_trades)
        except Exception as e:
            logger.error("AI 판단 실패, hold로 fallback", error=str(e), stock_code=stock_code)
            return AiDecisionResult(decision="hold", confidence=0.0, reasoning=f"AI 프로바이더 오류: {e}")
