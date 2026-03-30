"""Anthropic Claude API 기반 AI Advisor"""

import anthropic
import structlog

from app.worker.engine.ai_advisor.base import AiAdvisorBase, AiDecisionResult
from app.worker.engine.ai_advisor.prompts import get_prompt

logger = structlog.get_logger()


class ClaudeAdvisor(AiAdvisorBase):
    """Claude API Advisor (Structured Output via tool_use)"""

    def __init__(self, api_key: str, model: str = "claude-haiku-4-5-20251001", strategy_type: str = "scalping") -> None:
        self._client = anthropic.AsyncAnthropic(api_key=api_key)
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

        tools = [{
            "name": "make_trading_decision",
            "description": "매매 판단 결과를 반환합니다",
            "input_schema": {
                "type": "object",
                "properties": {
                    "decision": {"type": "string", "enum": ["buy", "sell", "hold"]},
                    "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                    "reasoning": {"type": "string"},
                },
                "required": ["decision", "confidence", "reasoning"],
            },
        }]

        response = await self._client.messages.create(
            model=self._model,
            max_tokens=500,
            system=self._system_prompt,
            tools=tools,
            tool_choice={"type": "tool", "name": "make_trading_decision"},
            messages=[{"role": "user", "content": user_message}],
        )

        for block in response.content:
            if block.type == "tool_use":
                result = block.input
                return AiDecisionResult(
                    decision=result["decision"],
                    confidence=result["confidence"],
                    reasoning=result["reasoning"],
                )

        return AiDecisionResult(decision="hold", confidence=0.0, reasoning="AI 응답 파싱 실패")
