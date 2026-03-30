"""AI 기반 공시 분석 — 5항목 점수 + 이벤트 분류 + 본문 포함"""

import structlog

from app.api.disclosure.model import Disclosure
from app.external.dart.client import DartClient
from app.worker.engine.ai_advisor.base import AiAdvisorBase, SwingScoreResult
from app.worker.engine.ai_advisor.config import create_ai_advisor

logger = structlog.get_logger()


class SwingAnalyzer:
    """공시 기반 스윙 매수 후보 분석 — 본문 포함"""

    def __init__(self, ai: AiAdvisorBase | None = None) -> None:
        self._ai = ai or create_ai_advisor(strategy_type="swing")
        self._dart = DartClient()

    async def analyze(self, disclosure: Disclosure) -> SwingScoreResult:
        """공시를 AI로 분석 (본문 요약 포함)"""
        # 공시 본문 추출 시도
        body_summary = await self._dart.get_document_summary(disclosure.rcept_no)
        if body_summary:
            logger.info("공시 본문 추출", rcept_no=disclosure.rcept_no, length=len(body_summary))

        return await self._ai.safe_score_disclosure(
            stock_code=disclosure.stock_code,
            corp_name=disclosure.corp_name,
            report_nm=disclosure.report_nm,
            corp_cls=disclosure.corp_cls,
            rcept_dt=disclosure.rcept_dt,
            body_summary=body_summary,
        )
