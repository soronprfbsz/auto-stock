"""AI Advisor 추상 인터페이스 + 공통 유틸"""

import json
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

    @staticmethod
    def build_prompt(
        stock_code: str,
        indicators: dict,
        trading_rules: list[dict] | None = None,
        recent_trades: list[dict] | None = None,
    ) -> str:
        """전략 공통 프롬프트 빌더"""
        parts = [
            f"## 종목: {stock_code}",
            f"\n## 기술적 지표\n```json\n{json.dumps(indicators, ensure_ascii=False, indent=2)}\n```",
        ]
        if trading_rules:
            parts.append(f"\n## 매매 원칙\n```json\n{json.dumps(trading_rules, ensure_ascii=False, indent=2)}\n```")
        if recent_trades:
            parts.append(f"\n## 최근 거래 이력\n```json\n{json.dumps(recent_trades[:5], ensure_ascii=False, indent=2)}\n```")
        parts.append("\n위 정보를 바탕으로 매매 판단을 해주세요.")
        return "\n".join(parts)
