"""AI 기반 공시 분석 — 매수 후보 점수화"""

import json

import structlog

from app.api.disclosure.model import Disclosure
from app.worker.engine.ai_advisor.base import AiAdvisorBase
from app.worker.engine.ai_advisor.config import create_ai_advisor

logger = structlog.get_logger()

ANALYSIS_PROMPT = """당신은 한국 주식시장 공시 분석 전문 AI입니다.

## 역할
공시 내용을 분석하여 1~2주 보유 스윙 매매의 매수 후보로 적합한지 점수화합니다.

## 평가 기준 (각 1~5점)
1. **긍부정**: 주가에 긍정적(5) ~ 부정적(1) 영향
2. **반복가능성**: 일회성(1) vs 지속적 수익 개선(5)
3. **이익기여도**: 실적에 미치는 영향이 미미(1) ~ 매우 큼(5)
4. **시장기대 대비**: 이미 반영(1) ~ 예상 밖 서프라이즈(5)
5. **업종파급력**: 해당 기업만(1) ~ 업종 전체 수혜(5)

## 응답 형식 (JSON)
{
  "total_score": 15,
  "sentiment": "positive",
  "scores": {"긍부정": 4, "반복가능성": 3, "이익기여도": 4, "시장기대대비": 2, "업종파급력": 2},
  "reasoning": "잠정실적 영업이익 전년 대비 30% 증가...",
  "recommendation": "buy"
}

recommendation: total_score >= 18이면 "buy", 12~17이면 "hold", 11 이하 "skip"
"""


class SwingAnalyzer:
    """공시 기반 스윙 매수 후보 분석"""

    def __init__(self, ai: AiAdvisorBase | None = None) -> None:
        self._ai = ai or create_ai_advisor()

    async def analyze(self, disclosure: Disclosure) -> dict:
        """단일 공시를 AI로 분석하여 점수화"""
        prompt = (
            f"## 공시 정보\n"
            f"- 기업명: {disclosure.corp_name}\n"
            f"- 종목코드: {disclosure.stock_code}\n"
            f"- 공시 제목: {disclosure.report_nm}\n"
            f"- 시장: {'코스피' if disclosure.corp_cls == 'Y' else '코스닥'}\n"
            f"- 공시일: {disclosure.rcept_dt}\n"
            f"\n위 공시를 분석하여 스윙 매매 관점에서 평가해주세요."
        )

        try:
            result = await self._ai.advise(
                stock_code=disclosure.stock_code,
                indicators={"disclosure": disclosure.report_nm, "corp_name": disclosure.corp_name},
                trading_rules=[],
            )
            try:
                parsed = json.loads(result.reasoning)
                return {
                    "total_score": parsed.get("total_score", 0),
                    "sentiment": parsed.get("sentiment", "neutral"),
                    "reasoning": parsed.get("reasoning", result.reasoning),
                    "recommendation": parsed.get("recommendation", "hold"),
                }
            except (json.JSONDecodeError, TypeError):
                return {
                    "total_score": int(result.confidence * 25),
                    "sentiment": result.decision if result.decision != "hold" else "neutral",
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
