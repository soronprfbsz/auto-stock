"""Google Gemini API 기반 AI Advisor"""

from typing import Any

import structlog
from google import genai
from google.genai import types
from pydantic import BaseModel, ConfigDict

from app.worker.engine.ai_advisor.base import AiAdvisorBase, AiDecisionResult
from app.worker.engine.ai_advisor.prompts import get_prompt

logger = structlog.get_logger()


class GeminiDecisionSchema(BaseModel):
    """Gemini Structured Output 스키마"""
    model_config = ConfigDict(extra="ignore")
    decision: str
    confidence: float
    reasoning: str


class GeminiAdvisor(AiAdvisorBase):
    """Google Gemini API Advisor"""

    def __init__(self, api_key: str, model: str = "gemini-2.5-flash", strategy_type: str = "scalping") -> None:
        self._client = genai.Client(api_key=api_key)
        self._model = model
        self._system_prompt = get_prompt(strategy_type)

    async def advise(
        self,
        stock_code: str,
        indicators: dict,
        trading_rules: list[dict],
        recent_trades: list[dict] | None = None,
    ) -> AiDecisionResult:
        user_message = self.build_prompt(stock_code, indicators, trading_rules, recent_trades)

        response = await self._client.aio.models.generate_content(
            model=self._model,
            contents=user_message,
            config=types.GenerateContentConfig(
                system_instruction=self._system_prompt,
                max_output_tokens=4096,
                thinking_config=types.ThinkingConfig(thinking_budget=0),
                response_mime_type="application/json",
                response_schema=GeminiDecisionSchema,
            ),
        )

        result = self._extract_result(response)
        decision = result.decision.lower().strip()
        if decision in ("매수", "buy"):
            decision = "buy"
        elif decision in ("매도", "sell"):
            decision = "sell"
        else:
            decision = "hold"
        return AiDecisionResult(decision=decision, confidence=result.confidence, reasoning=result.reasoning)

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
            logger.error("Gemini 응답 파싱 실패", raw=content[:500])
            raise

    @staticmethod
    def _clean_text(content: str) -> str:
        content = content.strip()
        if content.startswith("```"):
            content = content.split("\n", 1)[-1]
            content = content.rsplit("```", 1)[0].strip()
        return content
