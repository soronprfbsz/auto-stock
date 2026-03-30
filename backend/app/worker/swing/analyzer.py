"""AI 기반 공시 분석 — advisor 구조 통합"""

import structlog

from app.api.disclosure.model import Disclosure
from app.worker.engine.ai_advisor.base import AiAdvisorBase
from app.worker.engine.ai_advisor.config import create_ai_advisor

logger = structlog.get_logger()

# 스윙 전략 매수 후보 최소 점수 (AI confidence × 25 기준)
SWING_MIN_SCORE = 18


class SwingAnalyzer:
    """공시 기반 스윙 매수 후보 분석 — 기존 advisor 구조 활용"""

    def __init__(self, ai: AiAdvisorBase | None = None) -> None:
        self._ai = ai or create_ai_advisor(strategy_type="swing")

    async def analyze(self, disclosure: Disclosure) -> dict:
        """단일 공시를 AI로 분석하여 점수화"""
        indicators = {
            "공시_제목": disclosure.report_nm,
            "기업명": disclosure.corp_name,
            "종목코드": disclosure.stock_code,
            "시장": "코스피" if disclosure.corp_cls == "Y" else "코스닥",
            "공시일": disclosure.rcept_dt,
        }

        try:
            result = await self._ai.safe_advise(
                stock_code=disclosure.stock_code,
                indicators=indicators,
                trading_rules=[],
            )
            # confidence(0~1)를 25점 만점으로 변환
            score = int(result.confidence * 25)
            sentiment = "positive" if result.decision == "buy" else "negative" if result.decision == "sell" else "neutral"

            return {
                "total_score": score,
                "sentiment": sentiment,
                "reasoning": result.reasoning,
                "recommendation": result.decision,
            }
        except Exception as e:
            logger.error("공시 AI 분석 실패", error=str(e), rcept_no=disclosure.rcept_no)
            return {
                "total_score": 0,
                "sentiment": "neutral",
                "reasoning": f"분석 실패: {e}",
                "recommendation": "skip",
            }
