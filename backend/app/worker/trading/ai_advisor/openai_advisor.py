"""OpenAI GPT API 기반 AI Advisor"""

import json

import openai
import structlog

from app.worker.trading.ai_advisor.base import AiAdvisorBase, AiDecisionResult, SwingScoreResult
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
            "required": ["positivity", "persistence", "earnings_impact", "surprise", "sector_impact", "event_type", "risk_flags", "reasoning"],
        },
    },
}


class OpenAiAdvisor(AiAdvisorBase):
    """OpenAI API Advisor (Structured Output via response_format)"""

    def __init__(self, api_key: str, model: str = "gpt-4o-mini", strategy_type: str = "scalping", custom_prompt: str | None = None) -> None:
        self._client = openai.AsyncOpenAI(api_key=api_key)
        self._model = model
        self._system_prompt = custom_prompt or get_prompt(strategy_type)

    async def advise(
        self, stock_code: str, indicators: dict,
        recent_trades: list[dict] | None = None,
    ) -> AiDecisionResult:
        user_message = self.build_prompt(stock_code, indicators, recent_trades)
        response = await self._client.chat.completions.create(
            model=self._model, max_tokens=500, response_format=_DECISION_SCHEMA,
            messages=[
                {"role": "system", "content": self._system_prompt},
                {"role": "user", "content": user_message},
            ],
        )
        r = json.loads(response.choices[0].message.content or "{}")
        return AiDecisionResult(
            decision=r.get("decision", "hold"),
            confidence=r.get("confidence", 0.0),
            reasoning=r.get("reasoning", ""),
        )

    async def score_disclosure(
        self, stock_code: str, corp_name: str, report_nm: str,
        corp_cls: str, rcept_dt: str, body_summary: str = "",
    ) -> SwingScoreResult:
        parts = [
            f"## 공시 정보\n- 기업명: {corp_name}\n- 종목코드: {stock_code}",
            f"- 시장: {'코스피' if corp_cls == 'Y' else '코스닥'}",
            f"- 공시일: {rcept_dt}\n- 공시 제목: {report_nm}",
        ]
        if body_summary:
            parts.append(f"\n## 공시 본문 요약\n{body_summary[:1500]}")
        parts.append("\n각 항목을 1~5점으로 평가해주세요.")
        prompt = "\n".join(parts)
        response = await self._client.chat.completions.create(
            model=self._model, max_tokens=1000, response_format=_SWING_SCORE_SCHEMA,
            messages=[
                {"role": "system", "content": get_prompt("swing")},
                {"role": "user", "content": prompt},
            ],
        )
        r = json.loads(response.choices[0].message.content or "{}")
        return SwingScoreResult(
            positivity=min(5, max(1, r.get("positivity", 3))),
            persistence=min(5, max(1, r.get("persistence", 3))),
            earnings_impact=min(5, max(1, r.get("earnings_impact", 3))),
            surprise=min(5, max(1, r.get("surprise", 3))),
            sector_impact=min(5, max(1, r.get("sector_impact", 3))),
            event_type=r.get("event_type", "other"),
            risk_flags=r.get("risk_flags", []),
            reasoning=r.get("reasoning", ""),
            contract_ratio=r.get("contract_ratio"),
            yoy_growth=r.get("yoy_growth"),
            buyback_ratio=r.get("buyback_ratio"),
        )
