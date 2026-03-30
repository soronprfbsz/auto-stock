"""AI 기반 공시 분석 — 5항목 개별 점수화 (provider 통합)"""

import json

import structlog

from app.api.disclosure.model import Disclosure
from app.worker.engine.ai_advisor.base import AiAdvisorBase
from app.worker.engine.ai_advisor.config import create_ai_advisor

logger = structlog.get_logger()


class SwingAnalyzer:
    """공시 기반 스윙 매수 후보 분석 — 공통 advisor factory 사용"""

    def __init__(self, ai: AiAdvisorBase | None = None) -> None:
        self._ai = ai or create_ai_advisor(strategy_type="swing")

    async def analyze(self, disclosure: Disclosure) -> dict:
        """공시를 AI로 분석하여 5항목 점수 반환"""
        indicators = {
            "분석_유형": "공시_스윙_평가",
            "공시_제목": disclosure.report_nm,
            "기업명": disclosure.corp_name,
            "종목코드": disclosure.stock_code,
            "시장": "코스피" if disclosure.corp_cls == "Y" else "코스닥",
            "공시일": disclosure.rcept_dt,
            "평가_지시": (
                "각 항목을 1~5점으로 평가하세요: "
                "긍부정, 반복가능성, 이익기여도, 시장기대대비, 업종파급력. "
                "reasoning에 JSON으로 {positivity, persistence, earnings_impact, "
                "surprise, sector_impact, total_score, reasoning_text}를 넣어주세요."
            ),
        }

        try:
            result = await self._ai.safe_advise(
                stock_code=disclosure.stock_code,
                indicators=indicators,
                trading_rules=[],
            )
            return self._parse_scores(result.reasoning, result.confidence)
        except Exception as e:
            logger.error("공시 AI 분석 실패", error=str(e), rcept_no=disclosure.rcept_no)
            return self._empty_result(f"분석 실패: {e}")

    @staticmethod
    def _parse_scores(reasoning: str, confidence: float) -> dict:
        """AI 응답에서 5항목 점수 파싱 시도"""
        try:
            parsed = json.loads(reasoning)
            scores = {
                "긍부정": min(5, max(1, int(parsed.get("positivity", 3)))),
                "반복가능성": min(5, max(1, int(parsed.get("persistence", 3)))),
                "이익기여도": min(5, max(1, int(parsed.get("earnings_impact", 3)))),
                "시장기대대비": min(5, max(1, int(parsed.get("surprise", 3)))),
                "업종파급력": min(5, max(1, int(parsed.get("sector_impact", 3)))),
            }
            total = sum(scores.values())
            return {
                "total_score": total,
                "sentiment": "positive" if total >= 18 else "negative" if total <= 10 else "neutral",
                "reasoning": parsed.get("reasoning_text", reasoning),
                "scores": scores,
            }
        except (json.JSONDecodeError, TypeError, ValueError):
            # JSON 파싱 실패 시 confidence 기반 폴백
            score = min(25, max(5, int(confidence * 25)))
            return {
                "total_score": score,
                "sentiment": "positive" if score >= 18 else "neutral",
                "reasoning": reasoning,
                "scores": {"긍부정": 3, "반복가능성": 3, "이익기여도": 3, "시장기대대비": 3, "업종파급력": 3},
            }

    @staticmethod
    def _empty_result(reason: str) -> dict:
        return {
            "total_score": 0,
            "sentiment": "neutral",
            "reasoning": reason,
            "scores": {"긍부정": 0, "반복가능성": 0, "이익기여도": 0, "시장기대대비": 0, "업종파급력": 0},
        }
