"""Anthropic Claude API 기반 AI Advisor"""

import json

import anthropic
import structlog

from app.trading_engine.ai_advisor.base import AiAdvisorBase, AiDecisionResult

logger = structlog.get_logger()

SYSTEM_PROMPT = """당신은 한국 주식시장 전문 트레이딩 AI입니다.
기술적 지표와 매매 원칙을 바탕으로 매수/매도/관망을 판단합니다.
반드시 아래 JSON 형식으로만 응답하세요:
{"decision": "buy|sell|hold", "confidence": 0.0~1.0, "reasoning": "판단 근거"}"""


class ClaudeAdvisor(AiAdvisorBase):
    """Claude API Advisor (Structured Output via tool_use)"""

    def __init__(self, api_key: str, model: str = "claude-haiku-4-5-20251001") -> None:
        self._client = anthropic.AsyncAnthropic(api_key=api_key)
        self._model = model

    async def advise(
        self,
        stock_code: str,
        indicators: dict,
        trading_rules: list[dict],
        recent_trades: list[dict] | None = None,
    ) -> AiDecisionResult:
        # 프롬프트 구성
        user_message = self._build_prompt(stock_code, indicators, trading_rules, recent_trades)

        # Tool use로 Structured Output 강제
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
            system=SYSTEM_PROMPT,
            tools=tools,
            tool_choice={"type": "tool", "name": "make_trading_decision"},
            messages=[{"role": "user", "content": user_message}],
        )

        # tool_use 블록에서 결과 추출
        for block in response.content:
            if block.type == "tool_use":
                result = block.input
                return AiDecisionResult(
                    decision=result["decision"],
                    confidence=result["confidence"],
                    reasoning=result["reasoning"],
                )

        return AiDecisionResult(decision="hold", confidence=0.0, reasoning="AI 응답 파싱 실패")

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
            parts.append(f"\n## 최근 거래 이력 (최근 5건)\n```json\n{json.dumps(recent_trades[:5], ensure_ascii=False, indent=2)}\n```")
        parts.append("\n위 정보를 바탕으로 매매 판단을 해주세요.")
        return "\n".join(parts)

    @property
    def input_cost_per_million(self) -> float:
        """입력 토큰 100만개당 비용 (USD)"""
        cost_map = {"claude-haiku-4-5-20251001": 1.0, "claude-sonnet-4-6-20250514": 3.0}
        return cost_map.get(self._model, 1.0)

    @property
    def output_cost_per_million(self) -> float:
        cost_map = {"claude-haiku-4-5-20251001": 5.0, "claude-sonnet-4-6-20250514": 15.0}
        return cost_map.get(self._model, 5.0)
