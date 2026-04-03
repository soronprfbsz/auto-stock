"""Anthropic Claude API 기반 AI Advisor"""

import anthropic
import structlog

from app.worker.trading.ai_advisor.base import AiAdvisorBase, AiDecisionResult, SwingScoreResult
from app.worker.trading.ai_advisor.prompts import get_prompt

logger = structlog.get_logger()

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
            "contract_ratio": {"type": "number", "description": "계약금액/연매출 비율 (0.1=10%). 본문에 수치 없으면 생략"},
            "yoy_growth": {"type": "number", "description": "YoY 영업이익 증감률 (0.3=+30%). 본문에 수치 없으면 생략"},
            "buyback_ratio": {"type": "number", "description": "자사주금액/시총 비율 (0.03=3%). 본문에 수치 없으면 생략"},
        },
        "required": ["positivity", "persistence", "earnings_impact", "surprise", "sector_impact", "event_type", "risk_flags", "reasoning"],
    },
}


class ClaudeAdvisor(AiAdvisorBase):
    """Claude API Advisor (Structured Output via tool_use)"""

    def __init__(self, api_key: str, model: str = "claude-haiku-4-5-20251001", strategy_type: str = "scalping", custom_prompt: str | None = None) -> None:
        self._client = anthropic.AsyncAnthropic(api_key=api_key)
        self._model = model
        self._system_prompt = custom_prompt or get_prompt(strategy_type)

    async def advise(
        self, stock_code: str, indicators: dict,
        recent_trades: list[dict] | None = None,
    ) -> AiDecisionResult:
        user_message = self.build_prompt(stock_code, indicators, recent_trades)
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
            model=self._model, max_tokens=500, system=self._system_prompt,
            tools=tools, tool_choice={"type": "tool", "name": "make_trading_decision"},
            messages=[{"role": "user", "content": user_message}],
        )
        for block in response.content:
            if block.type == "tool_use":
                r = block.input
                return AiDecisionResult(decision=r["decision"], confidence=r["confidence"], reasoning=r["reasoning"])
        return AiDecisionResult(decision="hold", confidence=0.0, reasoning="AI 응답 파싱 실패")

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
        response = await self._client.messages.create(
            model=self._model, max_tokens=1000, system=get_prompt("swing"),
            tools=[_SWING_SCORE_TOOL], tool_choice={"type": "tool", "name": "score_disclosure"},
            messages=[{"role": "user", "content": prompt}],
        )
        for block in response.content:
            if block.type == "tool_use":
                r = block.input
                return SwingScoreResult(
                    positivity=min(5, max(1, r["positivity"])),
                    persistence=min(5, max(1, r["persistence"])),
                    earnings_impact=min(5, max(1, r["earnings_impact"])),
                    surprise=min(5, max(1, r["surprise"])),
                    sector_impact=min(5, max(1, r["sector_impact"])),
                    event_type=r.get("event_type", "other"),
                    risk_flags=r.get("risk_flags", []),
                    reasoning=r.get("reasoning", ""),
                    contract_ratio=r.get("contract_ratio"),
                    yoy_growth=r.get("yoy_growth"),
                    buyback_ratio=r.get("buyback_ratio"),
                )
        return SwingScoreResult(reasoning="Claude 응답 파싱 실패")
