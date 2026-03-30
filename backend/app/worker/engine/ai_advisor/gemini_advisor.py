"""Google Gemini API 기반 AI Advisor"""

import json

import structlog
from google import genai
from google.genai import types

from app.worker.engine.ai_advisor.base import AiAdvisorBase, AiDecisionResult

logger = structlog.get_logger()

SYSTEM_PROMPT = """당신은 한국 주식시장 전문 트레이딩 AI입니다.
기술적 지표와 매매 원칙을 바탕으로 매수/매도/관망을 판단합니다.
반드시 아래 JSON 형식으로만 응답하세요:
{"decision": "buy|sell|hold", "confidence": 0.0~1.0, "reasoning": "판단 근거"}"""

RESPONSE_SCHEMA = types.Schema(
    type=types.Type.OBJECT,
    properties={
        "decision": types.Schema(type=types.Type.STRING, enum=["buy", "sell", "hold"]),
        "confidence": types.Schema(type=types.Type.NUMBER),
        "reasoning": types.Schema(type=types.Type.STRING),
    },
    required=["decision", "confidence", "reasoning"],
)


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
                max_output_tokens=500,
                response_mime_type="application/json",
                response_schema=RESPONSE_SCHEMA,
            ),
        )

        content = response.text or "{}"
        # Gemini가 마크다운 코드블록으로 감싸는 경우 정제
        content = content.strip()
        if content.startswith("```"):
            content = content.split("\n", 1)[-1]
            content = content.rsplit("```", 1)[0]
            content = content.strip()
        try:
            result = json.loads(content)
        except json.JSONDecodeError:
            logger.error("Gemini 응답 JSON 파싱 실패", raw_response=content[:500])
            raise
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
