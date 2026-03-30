"""AI 기반 공시 분석 — 5항목 점수 + 이벤트 분류 + 리스크 플래그"""

import json

import structlog

from app.api.disclosure.model import Disclosure
from app.worker.engine.ai_advisor.base import AiAdvisorBase, SwingScoreResult
from app.worker.engine.ai_advisor.config import create_ai_advisor

logger = structlog.get_logger()


class SwingAnalyzer:
    """공시 기반 스윙 매수 후보 분석"""

    def __init__(self, ai: AiAdvisorBase | None = None) -> None:
        self._ai = ai or create_ai_advisor(strategy_type="swing")

    async def analyze(self, disclosure: Disclosure) -> SwingScoreResult:
        """공시를 AI로 분석하여 SwingScoreResult 반환"""
        return await self._ai.safe_score_disclosure(
            stock_code=disclosure.stock_code,
            corp_name=disclosure.corp_name,
            report_nm=disclosure.report_nm,
            corp_cls=disclosure.corp_cls,
            rcept_dt=disclosure.rcept_dt,
        )
