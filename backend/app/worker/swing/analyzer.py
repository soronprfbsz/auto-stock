"""AI 기반 공시 분석 — 매수 후보 점수화 (스윙 전용 프롬프트)"""

import json

import structlog
from google import genai
from google.genai import types
from pydantic import BaseModel, ConfigDict

from app.api.disclosure.model import Disclosure
from app.config import settings

logger = structlog.get_logger()

SWING_SYSTEM_PROMPT = """당신은 한국 주식시장 공시 분석 전문 AI입니다.

## 역할
공시 내용을 분석하여 1~2주 보유 스윙 매매의 매수 후보로 적합한지 점수화합니다.

## 평가 기준 (각 1~5점)
1. **긍부정**: 주가에 긍정적(5) ~ 부정적(1) 영향
2. **반복가능성**: 일회성(1) vs 지속적 수익 개선(5)
3. **이익기여도**: 실적에 미치는 영향이 미미(1) ~ 매우 큼(5)
4. **시장기대대비**: 이미 반영(1) ~ 예상 밖 서프라이즈(5)
5. **업종파급력**: 해당 기업만(1) ~ 업종 전체 수혜(5)

## 주의
- 거래 비용(매수+매도+세금)은 약 0.23%입니다
- 1~2주 보유 기준으로 최소 3% 이상 상승 여력이 보여야 매수 가치가 있습니다
- 자사주 매입은 긍정적이지만, 소규모면 영향 제한적입니다
- 수주/공급계약은 금액 규모와 연매출 대비 비율이 중요합니다
- 유상증자, 전환사채는 부정적 공시입니다"""


class SwingAnalysisResult(BaseModel):
    model_config = ConfigDict(extra="ignore")

    total_score: int
    sentiment: str
    reasoning: str
    recommendation: str


class SwingAnalyzer:
    """공시 기반 스윙 매수 후보 분석"""

    def __init__(self) -> None:
        if settings.ai_api_key:
            self._client = genai.Client(api_key=settings.ai_api_key)
        else:
            self._client = None
        self._model = settings.ai_model or "gemini-2.5-flash"

    async def analyze(self, disclosure: Disclosure) -> dict:
        """단일 공시를 AI로 분석하여 점수화"""
        if not self._client:
            logger.warning("AI API 키 미설정, 분석 스킵")
            return {"total_score": 0, "sentiment": "neutral", "reasoning": "AI 미설정", "recommendation": "skip"}

        prompt = (
            f"## 공시 정보\n"
            f"- 기업명: {disclosure.corp_name}\n"
            f"- 종목코드: {disclosure.stock_code}\n"
            f"- 시장: {'코스피' if disclosure.corp_cls == 'Y' else '코스닥'}\n"
            f"- 공시일: {disclosure.rcept_dt}\n"
            f"- 공시 제목: {disclosure.report_nm}\n"
            f"\n위 공시를 분석하여 스윙 매매(1~2주 보유) 관점에서 평가해주세요."
        )

        try:
            response = await self._client.aio.models.generate_content(
                model=self._model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=SWING_SYSTEM_PROMPT,
                    max_output_tokens=1024,
                    thinking_config=types.ThinkingConfig(thinking_budget=0),
                    response_mime_type="application/json",
                    response_schema=SwingAnalysisResult,
                ),
            )

            parsed = getattr(response, "parsed", None)
            if isinstance(parsed, SwingAnalysisResult):
                return parsed.model_dump()
            if isinstance(parsed, dict):
                return SwingAnalysisResult.model_validate(parsed).model_dump()

            text = (getattr(response, "text", "") or "{}").strip()
            if text.startswith("```"):
                text = text.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
            return SwingAnalysisResult.model_validate_json(text).model_dump()

        except Exception as e:
            logger.error("공시 AI 분석 실패", error=str(e), rcept_no=disclosure.rcept_no)
            return {"total_score": 0, "sentiment": "neutral", "reasoning": f"분석 실패: {e}", "recommendation": "skip"}
