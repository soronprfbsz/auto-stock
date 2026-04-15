"""Anthropic Claude API 기반 AI Advisor (thin wrapper)"""

import anthropic
import structlog

from app.worker.trading.ai_advisor.base import AiAdvisorBase
from app.worker.trading.ai_advisor.prompts import get_prompt

logger = structlog.get_logger()


_DECISION_TOOL = {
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
}


_SWING_SCORE_TOOL = {
    "name": "score_disclosure",
    "description": "공시 분석 결과를 5항목 점수 + 정량 수치로 반환합니다",
    "input_schema": {
        "type": "object",
        "properties": {
            "positivity": {"type": "integer", "minimum": 1, "maximum": 5, "description": "긍부정 1~5"},
            "persistence": {"type": "integer", "minimum": 1, "maximum": 5, "description": "반복가능성 1~5"},
            "earnings_impact": {"type": "integer", "minimum": 1, "maximum": 5, "description": "이익기여도 1~5"},
            "surprise": {"type": "integer", "minimum": 1, "maximum": 5, "description": "시장기대대비 1~5"},
            "sector_impact": {"type": "integer", "minimum": 1, "maximum": 5, "description": "업종파급력 1~5"},
            "event_type": {"type": "string", "enum": ["earnings", "contract", "buyback", "approval", "other"]},
            "risk_flags": {"type": "array", "items": {"type": "string"}, "description": "리스크 플래그"},
            "reasoning": {"type": "string"},
            "contract_ratio": {
                "type": "number",
                "description": "계약금액/연매출 비율 (0.1=10%). 본문에 수치 없으면 생략",
            },
            "yoy_growth": {"type": "number", "description": "YoY 영업이익 증감률 (0.3=+30%). 본문에 수치 없으면 생략"},
            "buyback_ratio": {
                "type": "number",
                "description": "자사주금액/시총 비율 (0.03=3%). 본문에 수치 없으면 생략",
            },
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
}


class ClaudeAdvisor(AiAdvisorBase):
    """Claude API Advisor (Structured Output via tool_use)"""

    def __init__(
        self,
        api_key: str,
        model: str = "claude-haiku-4-5-20251001",
        strategy_type: str = "scalping",
        custom_prompt: str | None = None,
    ) -> None:
        self._client = anthropic.AsyncAnthropic(api_key=api_key)
        self._model = model
        self._system_prompt = custom_prompt or get_prompt(strategy_type)

    async def _invoke_tool(self, *, system: str, prompt: str, tool: dict, max_tokens: int) -> dict:
        response = await self._client.messages.create(
            model=self._model,
            max_tokens=max_tokens,
            system=system,
            tools=[tool],
            tool_choice={"type": "tool", "name": tool["name"]},
            messages=[{"role": "user", "content": prompt}],
        )
        for block in response.content:
            if block.type == "tool_use":
                return dict(block.input)
        return {}

    async def _invoke_decision_raw(self, prompt: str, *, stock_code: str) -> dict:
        return await self._invoke_tool(
            system=self._system_prompt,
            prompt=prompt,
            tool=_DECISION_TOOL,
            max_tokens=500,
        )

    async def _invoke_swing_raw(self, prompt: str, *, stock_code: str) -> dict:
        return await self._invoke_tool(
            system=self._swing_system_prompt(),
            prompt=prompt,
            tool=_SWING_SCORE_TOOL,
            max_tokens=1000,
        )
