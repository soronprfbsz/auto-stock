"""AI 기반 공시 분석 — 룰 기반 1차 추출 + AI 검증 2단계 파이프라인"""

import structlog

from app.api.disclosure.model import Disclosure
from app.external.dart.client import DartClient
from app.external.dart.extractor import extract_quant_hints
from app.worker.engine.ai_advisor.base import AiAdvisorBase, SwingScoreResult
from app.worker.engine.ai_advisor.config import create_ai_advisor

logger = structlog.get_logger()


class SwingAnalyzer:
    """공시 기반 스윙 매수 후보 분석 — 룰 기반 수치 추출 → AI 검증"""

    def __init__(self, ai: AiAdvisorBase | None = None) -> None:
        self._ai = ai or create_ai_advisor(strategy_type="swing")
        self._dart = DartClient()

    async def analyze(self, disclosure: Disclosure) -> SwingScoreResult:
        """공시 분석 2단계: (1) 룰 기반 수치 추출 → (2) AI 검증·점수화"""
        # 1단계: 공시 본문 원문 추출
        body_text = await self._dart.get_document_summary(disclosure.rcept_no)

        # 2단계: 룰 기반 정량 수치 1차 추출
        quant_hints = extract_quant_hints(body_text) if body_text else None
        if quant_hints and quant_hints.has_any:
            logger.info(
                "정량 수치 사전 추출",
                rcept_no=disclosure.rcept_no,
                hits=quant_hints.raw_hits,
            )

        # 3단계: AI에게 본문 + 사전 추출값 함께 전달 (AI는 검증·보완)
        hint_section = quant_hints.to_prompt_section() if quant_hints else ""
        body_summary = f"{hint_section}\n\n{body_text}".strip() if body_text else hint_section

        return await self._ai.safe_score_disclosure(
            stock_code=disclosure.stock_code,
            corp_name=disclosure.corp_name,
            report_nm=disclosure.report_nm,
            corp_cls=disclosure.corp_cls,
            rcept_dt=disclosure.rcept_dt,
            body_summary=body_summary,
        )
