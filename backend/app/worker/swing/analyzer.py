"""AI 기반 공시 분석 — provider 통합, confidence 기반 점수화"""

import structlog

from app.api.disclosure.model import Disclosure
from app.worker.engine.ai_advisor.base import AiAdvisorBase
from app.worker.engine.ai_advisor.config import create_ai_advisor

logger = structlog.get_logger()

# confidence → 25점 만점 변환 기준
# 0.72 이상 = 18점 이상 (매수 후보)
SCORE_MULTIPLIER = 25


class SwingAnalyzer:
    """공시 기반 스윙 매수 후보 분석

    AI advisor의 표준 계약(decision/confidence/reasoning)을 그대로 사용.
    confidence(0~1)를 25점 만점으로 변환하여 점수화.
    """

    def __init__(self, ai: AiAdvisorBase | None = None) -> None:
        self._ai = ai or create_ai_advisor(strategy_type="swing")

    async def analyze(self, disclosure: Disclosure) -> dict:
        """공시를 AI로 분석하여 점수 반환"""
        indicators = {
            "분석_유형": "공시_스윙_평가",
            "공시_제목": disclosure.report_nm,
            "기업명": disclosure.corp_name,
            "종목코드": disclosure.stock_code,
            "시장": "코스피" if disclosure.corp_cls == "Y" else "코스닥",
            "공시일": disclosure.rcept_dt,
        }

        result = await self._ai.safe_advise(
            stock_code=disclosure.stock_code,
            indicators=indicators,
            trading_rules=[],
        )

        # confidence(0~1) → 25점 만점 변환
        score = min(25, max(0, round(result.confidence * SCORE_MULTIPLIER)))
        sentiment = "positive" if result.decision == "buy" else "negative" if result.decision == "sell" else "neutral"

        return {
            "total_score": score,
            "sentiment": sentiment,
            "reasoning": result.reasoning,
        }
