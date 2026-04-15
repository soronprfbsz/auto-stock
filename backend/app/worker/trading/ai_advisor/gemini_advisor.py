"""Google Gemini API 기반 AI Advisor"""

from typing import Any

import structlog
from google import genai
from google.genai import types
from pydantic import BaseModel, ConfigDict

from app.worker.trading.ai_advisor.base import AiAdvisorBase, AiDecisionResult, SwingScoreResult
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
    positivity: int       # 1~5
    persistence: int      # 1~5
    earnings_impact: int  # 1~5
    surprise: int         # 1~5
    sector_impact: int    # 1~5
    event_type: str       # earnings|contract|buyback|approval|other
    risk_flags: list[str] # ["overpriced","one_off","already_priced"]
    reasoning: str
    contract_ratio: float | None = None   # 계약금액/연매출 비율
    yoy_growth: float | None = None       # YoY 영업이익 증감률
    buyback_ratio: float | None = None    # 자사주금액/시총 비율


class GeminiAdvisor(AiAdvisorBase):
    """Google Gemini API Advisor"""

    def __init__(self, api_key: str, model: str = "gemini-2.5-flash", strategy_type: str = "scalping", custom_prompt: str | None = None) -> None:
        self._client = genai.Client(api_key=api_key)
        self._model = model
        self._system_prompt = custom_prompt or get_prompt(strategy_type)
        self._strategy_type = strategy_type

    async def advise(
        self, stock_code: str, indicators: dict,
        recent_trades: list[dict] | None = None,
    ) -> AiDecisionResult:
        """스캘핑용 판단"""
        user_message = self.build_prompt(stock_code, indicators, recent_trades)
        user_message += "\n\n응답 규칙: reasoning은 반드시 200자 이내의 단문으로 작성하세요."

        try:
            response = await self._client.aio.models.generate_content(
                model=self._model,
                contents=user_message,
                config=types.GenerateContentConfig(
                    system_instruction=self._system_prompt,
                    max_output_tokens=512,
                    thinking_config=types.ThinkingConfig(thinking_budget=0),
                    response_mime_type="application/json",
                    response_schema=_DecisionSchema,
                ),
            )
            result = self._parse(response, _DecisionSchema)
        except Exception as e:
            logger.warning(
                "Gemini JSON 파싱 실패, 짧은 응답으로 재시도",
                stock_code=stock_code,
                error=str(e),
                strategy=self._strategy_type,
            )
            retry_message = (
                f"{user_message}\n"
                "JSON 형식을 절대 깨지 말고, reasoning은 120자 이내 한 줄로만 작성하세요."
            )
            response = await self._client.aio.models.generate_content(
                model=self._model,
                contents=retry_message,
                config=types.GenerateContentConfig(
                    system_instruction=self._system_prompt,
                    max_output_tokens=256,
                    thinking_config=types.ThinkingConfig(thinking_budget=0),
                    response_mime_type="application/json",
                    response_schema=_DecisionSchema,
                ),
            )
            result = self._parse(response, _DecisionSchema)

        decision = result.decision.lower().strip()
        if decision in ("매수", "buy"):
            decision = "buy"
        elif decision in ("매도", "sell"):
            decision = "sell"
        else:
            decision = "hold"
        reasoning = (result.reasoning or "").strip()
        if len(reasoning) > 300:
            reasoning = f"{reasoning[:297]}..."
        return AiDecisionResult(decision=decision, confidence=result.confidence, reasoning=reasoning)

    async def score_disclosure(
        self, stock_code: str, corp_name: str, report_nm: str,
        corp_cls: str, rcept_dt: str, body_summary: str = "",
    ) -> SwingScoreResult:
        """스윙용 공시 분석 — Gemini 네이티브 구조화 응답"""
        parts = [
            "## 공시 정보",
            f"- 기업명: {corp_name}",
            f"- 종목코드: {stock_code}",
            f"- 시장: {'코스피' if corp_cls == 'Y' else '코스닥'}",
            f"- 공시일: {rcept_dt}",
            f"- 공시 제목: {report_nm}",
        ]
        if body_summary:
            parts.append(f"\n## 공시 본문 요약\n{body_summary[:1500]}")
        parts.append("\n각 항목을 1~5점으로 평가해주세요.")
        prompt = "\n".join(parts)

        response = await self._client.aio.models.generate_content(
            model=self._model,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=get_prompt("swing"),
                max_output_tokens=1024,
                thinking_config=types.ThinkingConfig(thinking_budget=0),
                response_mime_type="application/json",
                response_schema=_SwingScoreSchema,
            ),
        )

        r = self._parse(response, _SwingScoreSchema)
        return SwingScoreResult(
            positivity=min(5, max(1, r.positivity)),
            persistence=min(5, max(1, r.persistence)),
            earnings_impact=min(5, max(1, r.earnings_impact)),
            surprise=min(5, max(1, r.surprise)),
            sector_impact=min(5, max(1, r.sector_impact)),
            event_type=r.event_type if r.event_type in ("earnings", "contract", "buyback", "approval", "other") else "other",
            risk_flags=r.risk_flags or [],
            reasoning=r.reasoning,
            contract_ratio=r.contract_ratio,
            yoy_growth=r.yoy_growth,
            buyback_ratio=r.buyback_ratio,
        )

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
