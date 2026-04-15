"""OpenAI GPT API 기반 AI Advisor (thin wrapper)"""

import json

import openai
import structlog

from app.worker.trading.ai_advisor.base import AiAdvisorBase
from app.worker.trading.ai_advisor.prompts import get_prompt

logger = structlog.get_logger()

_DECISION_SCHEMA = {
    "type": "json_schema",
    "json_schema": {
        "name": "trading_decision",
        "schema": {
            "type": "object",
            "properties": {
                "decision": {"type": "string", "enum": ["buy", "sell", "hold"]},
                "confidence": {"type": "number"},
                "reasoning": {"type": "string"},
            },
            "required": ["decision", "confidence", "reasoning"],
        },
    },
}

_SWING_SCORE_SCHEMA = {
    "type": "json_schema",
    "json_schema": {
        "name": "swing_score",
        "schema": {
            "type": "object",
            "properties": {
                "positivity": {"type": "integer"},
                "persistence": {"type": "integer"},
                "earnings_impact": {"type": "integer"},
                "surprise": {"type": "integer"},
                "sector_impact": {"type": "integer"},
                "event_type": {"type": "string"},
                "risk_flags": {"type": "array", "items": {"type": "string"}},
                "reasoning": {"type": "string"},
                "contract_ratio": {"type": ["number", "null"], "description": "계약금액/연매출 비율"},
                "yoy_growth": {"type": ["number", "null"], "description": "YoY 영업이익 증감률"},
                "buyback_ratio": {"type": ["number", "null"], "description": "자사주금액/시총 비율"},
            },
            "required": [
                "positivity",
                "persistence",
                "earnings_impact",
                "surprise",
                "sector_impact",
                "event_type",
                "risk_flags",
                "reasoning",
            ],
        },
    },
}


class OpenAiAdvisor(AiAdvisorBase):
    """OpenAI API Advisor (Structured Output via response_format)"""

    def __init__(
        self,
        api_key: str,
        model: str = "gpt-4o-mini",
        strategy_type: str = "scalping",
        custom_prompt: str | None = None,
    ) -> None:
        self._client = openai.AsyncOpenAI(api_key=api_key)
        self._model = model
        self._system_prompt = custom_prompt or get_prompt(strategy_type)

    async def _invoke_structured(self, *, system: str, prompt: str, schema: dict, max_tokens: int) -> dict:
        response = await self._client.chat.completions.create(
            model=self._model,
            max_tokens=max_tokens,
            response_format=schema,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
        )
        return json.loads(response.choices[0].message.content or "{}")

    async def _invoke_decision_raw(self, prompt: str, *, stock_code: str) -> dict:
        return await self._invoke_structured(
            system=self._system_prompt,
            prompt=prompt,
            schema=_DECISION_SCHEMA,
            max_tokens=500,
        )

    async def _invoke_swing_raw(self, prompt: str, *, stock_code: str) -> dict:
        return await self._invoke_structured(
            system=self._swing_system_prompt(),
            prompt=prompt,
            schema=_SWING_SCORE_SCHEMA,
            max_tokens=1000,
        )
