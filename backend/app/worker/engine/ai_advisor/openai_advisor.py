"""OpenAI GPT API 기반 AI Advisor"""

import json

import openai
import structlog

from app.worker.engine.ai_advisor.base import AiAdvisorBase, AiDecisionResult
from app.worker.engine.ai_advisor.prompts import get_prompt

logger = structlog.get_logger()

RESPONSE_SCHEMA = {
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


class OpenAiAdvisor(AiAdvisorBase):
    """OpenAI API Advisor (Structured Output via response_format)"""

    def __init__(self, api_key: str, model: str = "gpt-4o-mini", strategy_type: str = "scalping") -> None:
        self._client = openai.AsyncOpenAI(api_key=api_key)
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

        response = await self._client.chat.completions.create(
            model=self._model,
            max_tokens=500,
            response_format=RESPONSE_SCHEMA,
            messages=[
                {"role": "system", "content": self._system_prompt},
                {"role": "user", "content": user_message},
            ],
        )

        content = response.choices[0].message.content or "{}"
        result = json.loads(content)
        return AiDecisionResult(
            decision=result.get("decision", "hold"),
            confidence=result.get("confidence", 0.0),
            reasoning=result.get("reasoning", ""),
        )
