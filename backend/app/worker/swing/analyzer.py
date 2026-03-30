"""AI 기반 공시 분석 — 5항목 개별 점수화 (score_disclosure 인터페이스)"""

import structlog

from app.api.disclosure.model import Disclosure
from app.worker.engine.ai_advisor.base import AiAdvisorBase
from app.worker.engine.ai_advisor.config import create_ai_advisor

logger = structlog.get_logger()


class SwingAnalyzer:
    """공시 기반 스윙 매수 후보 분석

    AI advisor의 score_disclosure() 메서드를 호출하여
    5항목 개별 점수(각 1~5, 합계 5~25)를 반환.
    """

    def __init__(self, ai: AiAdvisorBase | None = None) -> None:
        self._ai = ai or create_ai_advisor(strategy_type="swing")

    async def analyze(self, disclosure: Disclosure) -> dict:
        """공시를 AI로 분석하여 5항목 점수 반환"""
        result = await self._ai.safe_score_disclosure(
            stock_code=disclosure.stock_code,
            corp_name=disclosure.corp_name,
            report_nm=disclosure.report_nm,
            corp_cls=disclosure.corp_cls,
            rcept_dt=disclosure.rcept_dt,
        )

        return {
            "total_score": result.total_score,
            "sentiment": result.sentiment,
            "reasoning": result.reasoning,
            "scores": {
                "긍부정": result.positivity,
                "반복가능성": result.persistence,
                "이익기여도": result.earnings_impact,
                "시장기대대비": result.surprise,
                "업종파급력": result.sector_impact,
            },
        }
