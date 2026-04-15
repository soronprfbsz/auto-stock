"""AI Advisor 추상 인터페이스 + 공통 유틸"""

import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

import structlog

from app.worker.trading.ai_advisor.prompts import get_prompt

logger = structlog.get_logger()


def _clamp_int(value: Any, *, low: int = 1, high: int = 5, default: int = 3) -> int:
    try:
        return min(high, max(low, int(value)))
    except (TypeError, ValueError):
        return default


@dataclass
class ClosingPriceAssessment:
    """종가베팅 전략용 AI 평가 결과"""

    verdict: str  # "buy_ok" | "skip"
    reason: str
    confidence: float  # 0.0 ~ 1.0
    gap_up_probability: str  # "high" | "medium" | "low"


@dataclass
class RsiMomentumAssessment:
    """RSI 모멘텀 전략용 AI 평가 결과"""

    market_regime: str  # "normal" | "elevated" | "crisis"
    regime_reason: str
    stock_verdict: str  # "buy_ok" | "caution" | "skip"
    stock_reason: str
    confidence: float  # 0.0 ~ 1.0


@dataclass
class PullbackAssessment:
    """눌림목 반등 전략용 AI 평가 결과"""

    verdict: str  # "buy_ok" | "skip"
    reason: str
    bounce_score: int  # 0~100 반등 확률 점수
    confidence: float  # 0.0 ~ 1.0


@dataclass
class AiDecisionResult:
    """스캘핑용 AI 판단 결과"""

    decision: str  # buy | sell | hold
    confidence: float  # 0.0 ~ 1.0
    reasoning: str


@dataclass
class SwingScoreResult:
    """스윙용 AI 공시 분석 결과 — 5항목 개별 점수 + 이벤트 분류 + 정량 수치"""

    positivity: int = 3  # 긍부정 (1~5)
    persistence: int = 3  # 반복가능성 (1~5)
    earnings_impact: int = 3  # 이익기여도 (1~5)
    surprise: int = 3  # 시장기대대비 (1~5)
    sector_impact: int = 3  # 업종파급력 (1~5)
    event_type: str = "other"  # earnings|contract|buyback|approval|other
    risk_flags: list[str] = field(default_factory=list)  # ["overpriced","one_off","already_priced"]
    reasoning: str = ""
    # 정량 수치 (AI 추출, None = 본문에서 확인 불가)
    contract_ratio: float | None = None  # 계약금액/연매출 비율 (0.1 = 10%)
    yoy_growth: float | None = None  # YoY 영업이익 증감률 (0.3 = +30%, -0.5 = -50%)
    buyback_ratio: float | None = None  # 자사주 금액/시총 비율 (0.03 = 3%)

    @property
    def total_score(self) -> int:
        """AI 5항목 점수 합계 (5~25)"""
        return self.positivity + self.persistence + self.earnings_impact + self.surprise + self.sector_impact

    @property
    def quant_bonus(self) -> int:
        """정량 수치 기반 보정 점수 (0~5). 수치가 없으면 0."""
        bonus = 0
        if self.contract_ratio is not None:
            if self.contract_ratio >= 0.10:
                bonus += 2
            elif self.contract_ratio >= 0.05:
                bonus += 1
        if self.yoy_growth is not None:
            if self.yoy_growth >= 0.30:
                bonus += 2
            elif self.yoy_growth >= 0.0:
                bonus += 1
            # 흑자전환(이전 적자 → 현재 양수)은 yoy_growth가 매우 크게 들어옴 → 자동으로 +2
        if self.buyback_ratio is not None:
            if self.buyback_ratio >= 0.03:
                bonus += 2
            elif self.buyback_ratio >= 0.01:
                bonus += 1
            elif self.buyback_ratio < 0.01:
                bonus -= 1  # 규모가 너무 작으면 감점
        return max(0, min(5, bonus))

    @property
    def final_score(self) -> int:
        """진입 판단 기준 점수 = total_score + quant_bonus (5~30)"""
        return self.total_score + self.quant_bonus

    @property
    def sentiment(self) -> str:
        s = self.final_score
        if s >= 20:
            return "positive"
        if s <= 12:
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


class AiAdvisorBase(ABC):
    """AI 판단 추상 클래스 — SDK별 _invoke_* 훅만 구현하면 된다."""

    _system_prompt: str = ""

    # ---- 서브클래스 구현 훅 ----
    @abstractmethod
    async def _invoke_decision_raw(self, prompt: str, *, stock_code: str) -> dict:
        """스캘핑/전략 공통 의사결정 LLM 호출 → {'decision','confidence','reasoning'} dict.

        SDK별 구조화 응답 API를 사용해 dict를 반환. 재시도/파싱 실패 처리는
        서브클래스 재량 (기본 예외 발생 시 safe_advise에서 hold로 fallback).
        """
        ...

    @abstractmethod
    async def _invoke_swing_raw(self, prompt: str, *, stock_code: str) -> dict:
        """공시 스윙 분석 LLM 호출 → 11필드 dict 반환."""
        ...

    # ---- 템플릿 메서드 ----
    async def advise(
        self,
        stock_code: str,
        indicators: dict,
        recent_trades: list[dict] | None = None,
    ) -> AiDecisionResult:
        """스캘핑용 매매 판단 — 공통 템플릿 구현."""
        user_message = self.build_prompt(stock_code, indicators, recent_trades)
        raw = await self._invoke_decision_raw(user_message, stock_code=stock_code)
        return self._normalize_decision(raw)

    async def score_disclosure(
        self,
        stock_code: str,
        corp_name: str,
        report_nm: str,
        corp_cls: str,
        rcept_dt: str,
        body_summary: str = "",
    ) -> SwingScoreResult:
        """스윙용 공시 분석 — 공통 템플릿 구현."""
        if not body_summary:
            logger.warning("공시 본문 없음 — 제목 기반 분석", stock_code=stock_code, report_nm=report_nm)
        prompt = self._build_disclosure_prompt(
            stock_code=stock_code,
            corp_name=corp_name,
            report_nm=report_nm,
            corp_cls=corp_cls,
            rcept_dt=rcept_dt,
            body_summary=body_summary,
        )
        raw = await self._invoke_swing_raw(prompt, stock_code=stock_code)
        return self._normalize_swing(raw)

    # ---- dict → dataclass 변환 ----
    @staticmethod
    def _normalize_decision(raw: dict) -> AiDecisionResult:
        decision = str(raw.get("decision", "hold")).lower().strip()
        if decision in ("매수", "buy"):
            decision = "buy"
        elif decision in ("매도", "sell"):
            decision = "sell"
        elif decision not in ("buy", "sell", "hold"):
            decision = "hold"
        try:
            confidence = float(raw.get("confidence", 0.0))
        except (TypeError, ValueError):
            confidence = 0.0
        confidence = max(0.0, min(1.0, confidence))
        reasoning = (raw.get("reasoning") or "").strip()
        if len(reasoning) > 300:
            reasoning = f"{reasoning[:297]}..."
        return AiDecisionResult(decision=decision, confidence=confidence, reasoning=reasoning)

    @staticmethod
    def _normalize_swing(raw: dict) -> SwingScoreResult:
        event_type = raw.get("event_type", "other")
        if event_type not in ("earnings", "contract", "buyback", "approval", "other"):
            event_type = "other"
        return SwingScoreResult(
            positivity=_clamp_int(raw.get("positivity", 3)),
            persistence=_clamp_int(raw.get("persistence", 3)),
            earnings_impact=_clamp_int(raw.get("earnings_impact", 3)),
            surprise=_clamp_int(raw.get("surprise", 3)),
            sector_impact=_clamp_int(raw.get("sector_impact", 3)),
            event_type=event_type,
            risk_flags=list(raw.get("risk_flags") or []),
            reasoning=raw.get("reasoning", "") or "",
            contract_ratio=raw.get("contract_ratio"),
            yoy_growth=raw.get("yoy_growth"),
            buyback_ratio=raw.get("buyback_ratio"),
        )

    # ---- 공통 프롬프트 빌더 ----
    @staticmethod
    def _build_disclosure_prompt(
        *,
        stock_code: str,
        corp_name: str,
        report_nm: str,
        corp_cls: str,
        rcept_dt: str,
        body_summary: str = "",
    ) -> str:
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
        else:
            parts.append(
                "\n## 참고\n공시 본문이 제공되지 않았습니다. 제목에서 최대한 정보를 "
                "추출하여 해당 이벤트의 일반적 시장 영향을 기반으로 평가하세요. "
                "자기주식취득=긍정적, 유상증자=부정적 등 공시 유형별 통상적 영향을 반영하세요."
            )
        parts.append("\n각 항목을 1~5점으로 평가해주세요.")
        return "\n".join(parts)

    @staticmethod
    def _swing_system_prompt() -> str:
        return get_prompt("swing")

    async def safe_advise(
        self,
        stock_code: str,
        indicators: dict,
        recent_trades: list[dict] | None = None,
    ) -> AiDecisionResult:
        """장애 시 hold를 반환하는 안전한 판단"""
        try:
            return await self.advise(stock_code, indicators, recent_trades)
        except Exception as e:
            logger.error("AI 판단 실패, hold로 fallback", error=str(e), stock_code=stock_code)
            return AiDecisionResult(decision="hold", confidence=0.0, reasoning=f"AI 프로바이더 오류: {e}")

    async def assess_rsi_momentum(
        self,
        stock_code: str,
        corp_name: str,
        rsi: float,
        momentum_score: float,
        vkospi: float | None,
        index_trend: str = "",
        recent_disclosure_summary: str = "",
    ) -> "RsiMomentumAssessment":
        """RSI 모멘텀 전략용 시장 레짐 + 종목 negative catalyst 평가.

        프로바이더별 오버라이드 권장. 기본 구현은 advise()를 재사용.
        """
        indicators: dict = {
            "분석_유형": "RSI_모멘텀_레짐_평가",
            "종목코드": stock_code,
            "종목명": corp_name,
            "RSI_현재": rsi,
            "모멘텀_점수": momentum_score,
        }
        if vkospi is not None:
            indicators["VKOSPI"] = vkospi
        if index_trend:
            indicators["지수_추세"] = index_trend
        if recent_disclosure_summary:
            indicators["최근_공시_요약"] = recent_disclosure_summary[:800]

        result = await self.safe_advise(stock_code, indicators)
        # advise() 결과에서 레짐 판단 추론
        if result.confidence >= 0.7:
            regime = "normal"
            verdict = "buy_ok"
        elif result.confidence >= 0.4:
            regime = "elevated"
            verdict = "caution"
        else:
            regime = "crisis" if result.decision == "hold" else "elevated"
            verdict = "skip" if result.decision == "hold" else "caution"

        return RsiMomentumAssessment(
            market_regime=regime,
            regime_reason=result.reasoning[:200],
            stock_verdict=verdict,
            stock_reason=result.reasoning[:200],
            confidence=result.confidence,
        )

    async def safe_assess_rsi_momentum(
        self,
        stock_code: str,
        corp_name: str,
        rsi: float,
        momentum_score: float,
        vkospi: float | None = None,
        index_trend: str = "",
        recent_disclosure_summary: str = "",
    ) -> "RsiMomentumAssessment":
        """장애 시 normal/buy_ok 반환 (기술적 시그널 우선)"""
        try:
            return await self.assess_rsi_momentum(
                stock_code,
                corp_name,
                rsi,
                momentum_score,
                vkospi,
                index_trend,
                recent_disclosure_summary,
            )
        except Exception as e:
            logger.error("RSI 모멘텀 AI 평가 실패", error=str(e), stock_code=stock_code)
            return RsiMomentumAssessment(
                market_regime="normal",
                regime_reason="AI 오류 — 기술적 시그널 우선 적용",
                stock_verdict="buy_ok",
                stock_reason=f"평가 실패: {e}",
                confidence=0.5,
            )

    async def safe_score_disclosure(
        self,
        stock_code: str,
        corp_name: str,
        report_nm: str,
        corp_cls: str,
        rcept_dt: str,
        body_summary: str = "",
    ) -> SwingScoreResult:
        """장애 시 중립 점수를 반환하는 안전한 공시 분석"""
        try:
            return await self.score_disclosure(stock_code, corp_name, report_nm, corp_cls, rcept_dt, body_summary)
        except Exception as e:
            logger.error("공시 분석 실패", error=str(e), stock_code=stock_code)
            return SwingScoreResult(reasoning=f"분석 실패: {e}")

    async def assess_closing_price(
        self,
        stock_code: str,
        corp_name: str,
        detail: str,
    ) -> "ClosingPriceAssessment":
        """종가베팅 종목 AI 평가"""
        prompt = (
            f"## 종목: {corp_name}({stock_code})\n"
            f"## 기술적 스캔 결과\n{detail}\n\n"
            "위 종목이 종가베팅(15:20 매수, 다음날 오전 매도)에 적합한지 평가하세요."
        )
        result = await self.advise(
            stock_code=stock_code,
            indicators={"scan_detail": detail},
        )
        verdict = "buy_ok"
        gap_up = "medium"
        # sell + 높은 확신일 때만 skip. hold는 기술적 시그널 우선 (buy_ok)
        if result.decision == "sell" and result.confidence >= 0.7:
            verdict = "skip"
            gap_up = "low"
        elif result.confidence >= 0.8:
            gap_up = "high"

        return ClosingPriceAssessment(
            verdict=verdict,
            reason=result.reasoning[:200],
            confidence=result.confidence,
            gap_up_probability=gap_up,
        )

    async def safe_assess_closing_price(
        self,
        stock_code: str,
        corp_name: str,
        detail: str,
    ) -> "ClosingPriceAssessment":
        """장애 시 buy_ok 반환 (기술적 시그널 우선)"""
        try:
            return await self.assess_closing_price(stock_code, corp_name, detail)
        except Exception as e:
            logger.error("종가베팅 AI 평가 실패", error=str(e), stock_code=stock_code)
            return ClosingPriceAssessment(
                verdict="buy_ok",
                reason=f"평가 실패: {e}",
                confidence=0.5,
                gap_up_probability="medium",
            )

    async def assess_pullback(
        self,
        stock_code: str,
        corp_name: str,
        detail: str,
    ) -> "PullbackAssessment":
        """눌림목 반등 종목 AI 평가 — 눌림의 질과 반등 확률 산출"""
        result = await self.advise(
            stock_code=stock_code,
            indicators={"scan_detail": detail, "strategy": "pullback_bounce"},
        )
        bounce_score = int(result.confidence * 100)
        verdict = "buy_ok" if bounce_score >= 70 else "skip"

        return PullbackAssessment(
            verdict=verdict,
            reason=result.reasoning[:200],
            bounce_score=bounce_score,
            confidence=result.confidence,
        )

    async def safe_assess_pullback(
        self,
        stock_code: str,
        corp_name: str,
        detail: str,
    ) -> "PullbackAssessment":
        """장애 시 buy_ok 반환 (기술적 시그널 우선)"""
        try:
            return await self.assess_pullback(stock_code, corp_name, detail)
        except Exception as e:
            logger.error("눌림목 AI 평가 실패", error=str(e), stock_code=stock_code)
            return PullbackAssessment(
                verdict="buy_ok",
                reason=f"평가 실패: {e}",
                bounce_score=75,
                confidence=0.5,
            )

    @staticmethod
    def build_prompt(
        stock_code: str,
        indicators: dict,
        recent_trades: list[dict] | None = None,
    ) -> str:
        """전략 공통 프롬프트 빌더"""
        parts = [
            f"## 종목: {stock_code}",
            f"\n## 기술적 지표\n```json\n{json.dumps(indicators, ensure_ascii=False, indent=2)}\n```",
        ]
        if recent_trades:
            parts.append(
                f"\n## 최근 거래 이력\n```json\n{json.dumps(recent_trades[:5], ensure_ascii=False, indent=2)}\n```"
            )
        parts.append("\n위 정보를 바탕으로 매매 판단을 해주세요.")
        return "\n".join(parts)
