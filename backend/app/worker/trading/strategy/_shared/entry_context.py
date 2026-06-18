"""진입 시점 컨텍스트(`scan_detail.context`)를 조립하는 헬퍼.

3전략(closing_price · breakout · pullback) engine이 `record_scan_detail` 호출 시
`context=build_entry_context(...)` 한 줄로 spec §4.2의 JSON 스키마를 채울 수 있게 한다.

순수 함수 + 데이터 변환만 — DB · KIS API · 시간 의존성 없음.
"""

from datetime import datetime
from typing import Any

from app.common.market.index_session import IndexSession
from app.worker.trading.ai_advisor.base import (
    ClosingPriceAssessment,
    PullbackAssessment,
)
from app.worker.trading.strategy.closing_price.breakout_scanner import BreakoutCandidate
from app.worker.trading.strategy.closing_price.scanner import ClosingPriceCandidate
from app.worker.trading.strategy.pullback.scanner import PullbackCandidate


def serialize_ai_assessment(
    assessment: ClosingPriceAssessment | PullbackAssessment | None,
) -> dict[str, Any] | None:
    """AI advisor 결과 dataclass → spec §4.2 `context.ai` 스키마 dict.

    공통 키(verdict/confidence/reason)는 평탄하게, 전략별 키는 `extra`에 넣는다.
    """
    if assessment is None:
        return None
    if isinstance(assessment, ClosingPriceAssessment):
        return {
            "verdict": assessment.verdict,
            "confidence": assessment.confidence,
            "reason": assessment.reason,
            "extra": {"gap_up_probability": assessment.gap_up_probability},
        }
    if isinstance(assessment, PullbackAssessment):
        return {
            "verdict": assessment.verdict,
            "confidence": assessment.confidence,
            "reason": assessment.reason,
            "extra": {"bounce_score": assessment.bounce_score},
        }
    raise TypeError(f"Unsupported assessment type: {type(assessment).__name__}")


def extract_score_components(strategy_type: str, candidate: Any) -> dict[str, Any]:
    """전략별 candidate dataclass → spec §4.2 `context.score_components` dict.

    raw 입력(거래량비/등락률 등)과 종합 점수(total_score)를 모두 포함한다.
    개별 항목 점수(volume_score/high_score 등)는 P3에서 신 score 비교 시 추가.
    """
    if strategy_type == "closing_price":
        if not isinstance(candidate, ClosingPriceCandidate):
            raise TypeError(f"expected ClosingPriceCandidate, got {type(candidate).__name__}")
        return {
            "volume_ratio": candidate.volume_ratio,
            "high_change_pct": candidate.high_change_pct,
            "bb_proximity": candidate.bb_proximity,
            "trading_value": candidate.trading_value,
            "total_score": candidate.score,
            # 2026-06-18 계측 추가 — 변동성/이격 ↔ 손익 분석용(게이트 아님).
            "realized_vol": candidate.realized_vol,
            "ma_gap_pct": candidate.ma_gap_pct,
        }
    if strategy_type == "breakout":
        if not isinstance(candidate, BreakoutCandidate):
            raise TypeError(f"expected BreakoutCandidate, got {type(candidate).__name__}")
        return {
            "change_rate": candidate.change_rate,
            "volume_ratio": candidate.volume_ratio,
            "close_vs_high": candidate.close_vs_high,
            "trading_value": candidate.trading_value,
            "total_score": candidate.score,
        }
    if strategy_type == "pullback":
        if not isinstance(candidate, PullbackCandidate):
            raise TypeError(f"expected PullbackCandidate, got {type(candidate).__name__}")
        return {
            "high_change_pct": candidate.high_change_pct,
            "pullback_pct": candidate.pullback_pct,
            "trading_value": candidate.trading_value,
            "total_score": candidate.score,
        }
    raise ValueError(f"unsupported strategy_type: {strategy_type}")


def build_entry_context(
    *,
    strategy_type: str,
    candidate: Any,
    session: IndexSession,
    captured_phase: str,
    captured_at: datetime,
    trading_minute_kst: str,
    ai_assessment: ClosingPriceAssessment | PullbackAssessment | None,
) -> dict[str, Any]:
    """spec §4.2의 `scan_detail.context` 스키마를 채워 반환.

    P3에서 신 score / 신 게이트가 들어오면 `shadow` 키에 dict를 채울 예정 — 현재는 None.
    """
    return {
        "captured_at": captured_at.isoformat(),
        "captured_phase": captured_phase,
        "session": {
            "kospi_change_pct": session.kospi_change_pct,
            "kosdaq_change_pct": session.kosdaq_change_pct,
            "trading_minute_kst": trading_minute_kst,
        },
        "score_components": extract_score_components(strategy_type, candidate),
        "ai": serialize_ai_assessment(ai_assessment),
        "shadow": None,
    }
