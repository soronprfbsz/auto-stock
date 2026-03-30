"""AI 기반 공시 분석 — 5항목 개별 점수화"""

import structlog
from google import genai
from google.genai import types
from pydantic import BaseModel, ConfigDict

from app.api.disclosure.model import Disclosure
from app.config import settings
from app.worker.engine.ai_advisor.prompts import get_prompt

logger = structlog.get_logger()


class SwingScoreResult(BaseModel):
    """스윙 AI 분석 응답 스키마 (5항목 개별 점수)"""
    model_config = ConfigDict(extra="ignore")

    positivity: int         # 긍부정 (1~5)
    persistence: int        # 반복가능성 (1~5)
    earnings_impact: int    # 이익기여도 (1~5)
    surprise: int           # 시장기대대비 (1~5)
    sector_impact: int      # 업종파급력 (1~5)
    reasoning: str          # 판단 근거


class SwingAnalyzer:
    """공시 기반 스윙 매수 후보 분석 — 5항목 개별 점수"""

    def __init__(self) -> None:
        if settings.ai_api_key:
            self._client = genai.Client(api_key=settings.ai_api_key)
        else:
            self._client = None
        self._model = settings.ai_model or "gemini-2.5-flash"
        self._system_prompt = get_prompt("swing")

    async def analyze(self, disclosure: Disclosure) -> dict:
        """공시를 AI로 분석하여 5항목 점수 반환"""
        if not self._client:
            logger.warning("AI API 키 미설정")
            return self._empty_result("AI 미설정")

        prompt = (
            f"## 공시 정보\n"
            f"- 기업명: {disclosure.corp_name}\n"
            f"- 종목코드: {disclosure.stock_code}\n"
            f"- 시장: {'코스피' if disclosure.corp_cls == 'Y' else '코스닥'}\n"
            f"- 공시일: {disclosure.rcept_dt}\n"
            f"- 공시 제목: {disclosure.report_nm}\n"
            f"\n각 항목을 1~5점으로 평가하고, 합산 점수(5~25)와 근거를 제시해주세요."
        )

        try:
            response = await self._client.aio.models.generate_content(
                model=self._model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=self._system_prompt,
                    max_output_tokens=1024,
                    thinking_config=types.ThinkingConfig(thinking_budget=0),
                    response_mime_type="application/json",
                    response_schema=SwingScoreResult,
                ),
            )

            result = self._parse_response(response)
            total = result.positivity + result.persistence + result.earnings_impact + result.surprise + result.sector_impact
            sentiment = "positive" if total >= 18 else "negative" if total <= 10 else "neutral"

            return {
                "total_score": total,
                "sentiment": sentiment,
                "reasoning": result.reasoning,
                "scores": {
                    "긍부정": result.positivity,
                    "반복가능성": result.persistence,
                    "이익기여도": result.earnings_impact,
                    "시장기대대비": result.surprise,
                    "업종파급력": result.sector_impact,
                },
            }
        except Exception as e:
            logger.error("공시 AI 분석 실패", error=str(e), rcept_no=disclosure.rcept_no)
            return self._empty_result(f"분석 실패: {e}")

    def _parse_response(self, response) -> SwingScoreResult:
        parsed = getattr(response, "parsed", None)
        if isinstance(parsed, SwingScoreResult):
            return parsed
        if isinstance(parsed, dict):
            return SwingScoreResult.model_validate(parsed)
        text = (getattr(response, "text", "") or "{}").strip()
        if text.startswith("```"):
            text = text.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
        return SwingScoreResult.model_validate_json(text)

    @staticmethod
    def _empty_result(reason: str) -> dict:
        return {
            "total_score": 0,
            "sentiment": "neutral",
            "reasoning": reason,
            "scores": {"긍부정": 0, "반복가능성": 0, "이익기여도": 0, "시장기대대비": 0, "업종파급력": 0},
        }
