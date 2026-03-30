"""Google Gemini API 기반 AI Advisor"""

import json
from typing import Any

import structlog
from google import genai
from google.genai import types
from pydantic import BaseModel, ConfigDict

from app.worker.engine.ai_advisor.base import AiAdvisorBase, AiDecisionResult

logger = structlog.get_logger()

SYSTEM_PROMPT = """당신은 한국 주식시장 전문 트레이딩 AI입니다.
기술적 지표와 매매 원칙을 바탕으로 매수/매도/관망을 판단합니다.
스키마에 맞는 구조화된 결과만 반환하세요."""


class GeminiDecisionSchema(BaseModel):
    """Gemini Structured Output 스키마"""

    model_config = ConfigDict(extra="ignore")

    decision: str
    confidence: float
    reasoning: str


class GeminiAdvisor(AiAdvisorBase):
    """Google Gemini API Advisor (Structured Output via response_schema)"""

    def __init__(self, api_key: str, model: str = "gemini-2.5-flash") -> None:
        self._client = genai.Client(api_key=api_key)
        self._model = model

    async def advise(
        self,
        stock_code: str,
        indicators: dict,
        trading_rules: list[dict],
        recent_trades: list[dict] | None = None,
    ) -> AiDecisionResult:
        user_message = self._build_prompt(stock_code, indicators, trading_rules, recent_trades)

        response = await self._client.aio.models.generate_content(
            model=self._model,
            contents=user_message,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                max_output_tokens=1024,
                response_mime_type="application/json",
                response_schema=GeminiDecisionSchema,
            ),
        )

        result = self._extract_result(response)
        return AiDecisionResult(
            decision=result.decision,
            confidence=result.confidence,
            reasoning=result.reasoning,
        )

    def _build_prompt(
        self, stock_code: str, indicators: dict,
        trading_rules: list[dict], recent_trades: list[dict] | None,
    ) -> str:
        parts = [
            f"## 종목: {stock_code}",
            f"\n## 기술적 지표\n```json\n{json.dumps(indicators, ensure_ascii=False, indent=2)}\n```",
            f"\n## 매매 원칙\n```json\n{json.dumps(trading_rules, ensure_ascii=False, indent=2)}\n```",
        ]
        if recent_trades:
            parts.append(f"\n## 최근 거래 이력\n```json\n{json.dumps(recent_trades[:5], ensure_ascii=False, indent=2)}\n```")
        parts.append("\n위 정보를 바탕으로 매매 판단을 해주세요.")
        return "\n".join(parts)

    @classmethod
    def _extract_result(cls, response: Any) -> GeminiDecisionSchema:
        parsed = getattr(response, "parsed", None)
        if isinstance(parsed, GeminiDecisionSchema):
            return parsed
        if isinstance(parsed, dict):
            return GeminiDecisionSchema.model_validate(parsed)

        content = cls._clean_text(getattr(response, "text", "") or "{}")
        try:
            return GeminiDecisionSchema.model_validate_json(content)
        except Exception:
            logger.error(
                "Gemini 응답 JSON 파싱 실패",
                raw_response=content[:500],
                finish_reason=cls._extract_finish_reason(response),
                has_parsed=parsed is not None,
            )
            raise

    @staticmethod
    def _clean_text(content: str) -> str:
        content = content.strip()
        if content.startswith("```"):
            content = content.split("\n", 1)[-1]
            content = content.rsplit("```", 1)[0]
            content = content.strip()
        return content

    @staticmethod
    def _extract_finish_reason(response: Any) -> str | None:
        candidates = getattr(response, "candidates", None) or []
        if not candidates:
            return None
        return getattr(candidates[0], "finish_reason", None)
