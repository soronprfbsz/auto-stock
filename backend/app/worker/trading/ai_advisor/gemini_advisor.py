"""Google Gemini API 기반 AI Advisor (thin wrapper)"""

from typing import Any

import structlog
from google import genai
from google.genai import types
from pydantic import BaseModel, ConfigDict

from app.worker.trading.ai_advisor.base import AiAdvisorBase
from app.worker.trading.ai_advisor.prompts import get_prompt

logger = structlog.get_logger()


class _DecisionSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")
    decision: str
    confidence: float
    reasoning: str


class _SwingScoreSchema(BaseModel):
    """Gemini 구조화 응답: 5항목 점수 + 이벤트 분류 + 정량 수치"""

    model_config = ConfigDict(extra="ignore")
    positivity: int
    persistence: int
    earnings_impact: int
    surprise: int
    sector_impact: int
    event_type: str
    risk_flags: list[str]
    reasoning: str
    contract_ratio: float | None = None
    yoy_growth: float | None = None
    buyback_ratio: float | None = None


class GeminiAdvisor(AiAdvisorBase):
    """Google Gemini API Advisor"""

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-2.5-flash",
        strategy_type: str = "scalping",
        custom_prompt: str | None = None,
    ) -> None:
        self._client = genai.Client(api_key=api_key)
        self._model = model
        self._system_prompt = custom_prompt or get_prompt(strategy_type)
        self._strategy_type = strategy_type

    async def _generate(self, *, system: str, prompt: str, schema: type, max_tokens: int) -> Any:
        return await self._client.aio.models.generate_content(
            model=self._model,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=system,
                max_output_tokens=max_tokens,
                thinking_config=types.ThinkingConfig(thinking_budget=0),
                response_mime_type="application/json",
                response_schema=schema,
            ),
        )

    async def _invoke_decision_raw(self, prompt: str, *, stock_code: str) -> dict:
        user_message = f"{prompt}\n\n응답 규칙: reasoning은 반드시 200자 이내의 단문으로 작성하세요."
        try:
            response = await self._generate(
                system=self._system_prompt,
                prompt=user_message,
                schema=_DecisionSchema,
                max_tokens=512,
            )
            parsed = self._parse(response, _DecisionSchema)
        except Exception as e:
            logger.warning(
                "Gemini JSON 파싱 실패, 짧은 응답으로 재시도",
                stock_code=stock_code,
                error=str(e),
                strategy=self._strategy_type,
            )
            retry_message = f"{user_message}\nJSON 형식을 절대 깨지 말고, reasoning은 120자 이내 한 줄로만 작성하세요."
            response = await self._generate(
                system=self._system_prompt,
                prompt=retry_message,
                schema=_DecisionSchema,
                max_tokens=256,
            )
            parsed = self._parse(response, _DecisionSchema)
        return parsed.model_dump()

    async def _invoke_swing_raw(self, prompt: str, *, stock_code: str) -> dict:
        response = await self._generate(
            system=self._swing_system_prompt(),
            prompt=prompt,
            schema=_SwingScoreSchema,
            max_tokens=1024,
        )
        return self._parse(response, _SwingScoreSchema).model_dump()

    @classmethod
    def _parse(cls, response: Any, schema: type) -> Any:
        parsed = getattr(response, "parsed", None)
        if isinstance(parsed, schema):
            return parsed
        if isinstance(parsed, dict):
            return schema.model_validate(parsed)
        text = (getattr(response, "text", "") or "{}").strip()
        if text.startswith("```"):
            text = text.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
        return schema.model_validate_json(text)
