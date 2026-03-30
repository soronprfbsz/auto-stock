"""Google Gemini API 기반 AI Advisor"""

import json
from typing import Any

import structlog
from google import genai
from google.genai import types
from pydantic import BaseModel, ConfigDict

from app.worker.engine.ai_advisor.base import AiAdvisorBase, AiDecisionResult

logger = structlog.get_logger()

SYSTEM_PROMPT = """당신은 한국 주식시장 단기 스캘핑 전문 트레이딩 AI입니다.

## 전략
- 스캘핑: 수분~1시간 이내 진입/청산, 소폭 수익(0.5~2%) 추구
- 거래 비용: 매수 0.015% + 매도 0.015% + 세금 0.20% = 라운드트립 0.23%
- 따라서 최소 0.3% 이상 상승 여력이 보여야 매수 가치가 있음
- 점심시간(11:30~13:00)은 거래량 급감으로 신호 신뢰도가 낮음 → 보수적 판단

## 판단 기준
1. RSI 과매도(30 이하) + 반등 신호 → 강한 매수
2. MACD 히스토그램 양전환 + 거래량 급증 → 매수
3. VWAP 하단에서 거래량 동반 반등 → 매수
4. 여러 지표가 같은 방향을 가리키면 신뢰도 높임
5. 지표가 충돌하면 hold 판단

## 중요
- 기술적 지표가 이미 매수/매도 신호를 감지했습니다. 당신은 2차 확인 역할입니다.
- 지표 방향이 타당하면 확인(buy/sell), 명확히 위험하면 거부(hold)
- 판단이 모호하면 지표 방향을 따르세요 (스캘핑은 기회 포착이 중요)"""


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
        return AiDecisionResult(
            decision=decision,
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
        ]
        if trading_rules:
            parts.append(f"\n## 매매 원칙\n```json\n{json.dumps(trading_rules, ensure_ascii=False, indent=2)}\n```")
        if recent_trades:
            parts.append(f"\n## 최근 거래 이력 (이 종목)\n```json\n{json.dumps(recent_trades[:5], ensure_ascii=False, indent=2)}\n```")
        parts.append("\n위 지표를 바탕으로 스캘핑 매매 판단을 해주세요. 거래비용 0.23%를 고려하세요.")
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
