"""OpenAI GPT API 기반 AI Advisor"""

import json

import openai
import structlog

from app.trading_engine.ai_advisor.base import AiAdvisorBase, AiDecisionResult

logger = structlog.get_logger()

SYSTEM_PROMPT = """당신은 한국 주식시장 전문 트레이딩 AI입니다.
기술적 지표와 매매 원칙을 바탕으로 매수/매도/관망을 판단합니다.
반드시 아래 JSON 형식으로만 응답하세요."""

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

    def __init__(self, api_key: str, model: str = "gpt-4o-mini") -> None:
        self._client = openai.AsyncOpenAI(api_key=api_key)
        self._model = model

    async def advise(
        self,
        stock_code: str,
        indicators: dict,
        trading_rules: list[dict],
        recent_trades: list[dict] | None = None,
    ) -> AiDecisionResult:
        user_message = self._build_prompt(stock_code, indicators, trading_rules, recent_trades)

        response = await self._client.chat.completions.create(
            model=self._model,
            max_tokens=500,
            response_format=RESPONSE_SCHEMA,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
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
