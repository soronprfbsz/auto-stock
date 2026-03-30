"""AI Advisor 추상 인터페이스 + 공통 유틸"""

import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

import structlog

logger = structlog.get_logger()


@dataclass
class AiDecisionResult:
    """스캘핑용 AI 판단 결과"""
    decision: str  # buy | sell | hold
    confidence: float  # 0.0 ~ 1.0
    reasoning: str


@dataclass
class SwingScoreResult:
    """스윙용 AI 공시 분석 결과 — 5항목 개별 점수 + 이벤트 분류"""
    positivity: int = 3       # 긍부정 (1~5)
    persistence: int = 3      # 반복가능성 (1~5)
    earnings_impact: int = 3  # 이익기여도 (1~5)
    surprise: int = 3         # 시장기대대비 (1~5)
    sector_impact: int = 3    # 업종파급력 (1~5)
    event_type: str = "other"  # earnings|contract|buyback|approval|other
    risk_flags: list[str] = field(default_factory=list)  # ["overpriced","one_off","already_priced"]
    reasoning: str = ""

    @property
    def total_score(self) -> int:
        return self.positivity + self.persistence + self.earnings_impact + self.surprise + self.sector_impact

    @property
    def sentiment(self) -> str:
        s = self.total_score
        if s >= 18:
            return "positive"
        if s <= 10:
            return "negative"
        return "neutral"

    @property
    def max_hold_days(self) -> int:
        """이벤트 타입별 최대 보유 거래일"""
        return {
            "earnings": 10,
            "contract": 15,
            "buyback": 7,
            "approval": 10,
            "other": 5,
        }.get(self.event_type, 10)

    @property
    def position_ratio(self) -> float:
        """점수 연동 포지션 비율"""
        s = self.total_score
        if s >= 22:
            return 0.15
        if s >= 18:
            return 0.10
        return 0.06


class AiAdvisorBase(ABC):
    """AI 판단 추상 클래스"""

    @abstractmethod
    async def advise(
        self, stock_code: str, indicators: dict,
        trading_rules: list[dict], recent_trades: list[dict] | None = None,
    ) -> AiDecisionResult:
        """스캘핑용 매매 판단"""
        ...

    async def score_disclosure(
        self, stock_code: str, corp_name: str, report_nm: str,
        corp_cls: str, rcept_dt: str, body_summary: str = "",
    ) -> SwingScoreResult:
        """스윙용 공시 분석 — 5항목 점수. 프로바이더별 오버라이드 권장."""
        indicators = {
            "분석_유형": "공시_스윙_평가",
            "공시_제목": report_nm,
            "기업명": corp_name,
            "시장": "코스피" if corp_cls == "Y" else "코스닥",
            "공시일": rcept_dt,
        }
        if body_summary:
            indicators["공시_본문_요약"] = body_summary[:1500]
        result = await self.safe_advise(stock_code, indicators, [])
        base = min(5, max(1, round(result.confidence * 5)))
        return SwingScoreResult(
            positivity=base, persistence=base, earnings_impact=base,
            surprise=base, sector_impact=base, reasoning=result.reasoning,
        )

    async def safe_advise(
        self, stock_code: str, indicators: dict,
        trading_rules: list[dict], recent_trades: list[dict] | None = None,
    ) -> AiDecisionResult:
        """장애 시 hold를 반환하는 안전한 판단"""
        try:
            return await self.advise(stock_code, indicators, trading_rules, recent_trades)
        except Exception as e:
            logger.error("AI 판단 실패, hold로 fallback", error=str(e), stock_code=stock_code)
            return AiDecisionResult(decision="hold", confidence=0.0, reasoning=f"AI 프로바이더 오류: {e}")

    async def safe_score_disclosure(
        self, stock_code: str, corp_name: str, report_nm: str,
        corp_cls: str, rcept_dt: str, body_summary: str = "",
    ) -> SwingScoreResult:
        """장애 시 중립 점수를 반환하는 안전한 공시 분석"""
        try:
            return await self.score_disclosure(stock_code, corp_name, report_nm, corp_cls, rcept_dt, body_summary)
        except Exception as e:
            logger.error("공시 분석 실패", error=str(e), stock_code=stock_code)
            return SwingScoreResult(reasoning=f"분석 실패: {e}")

    @staticmethod
    def build_prompt(
        stock_code: str, indicators: dict,
        trading_rules: list[dict] | None = None,
        recent_trades: list[dict] | None = None,
    ) -> str:
        """전략 공통 프롬프트 빌더"""
        parts = [
            f"## 종목: {stock_code}",
            f"\n## 기술적 지표\n```json\n{json.dumps(indicators, ensure_ascii=False, indent=2)}\n```",
        ]
        if trading_rules:
            parts.append(f"\n## 매매 원칙\n```json\n{json.dumps(trading_rules, ensure_ascii=False, indent=2)}\n```")
        if recent_trades:
            parts.append(f"\n## 최근 거래 이력\n```json\n{json.dumps(recent_trades[:5], ensure_ascii=False, indent=2)}\n```")
        parts.append("\n위 정보를 바탕으로 매매 판단을 해주세요.")
        return "\n".join(parts)
