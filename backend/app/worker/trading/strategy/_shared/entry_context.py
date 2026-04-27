"""진입 시점 컨텍스트(`scan_detail.context`)를 조립하는 헬퍼.

3전략(closing_price · breakout · pullback) engine이 `record_scan_detail` 호출 시
`context=build_entry_context(...)` 한 줄로 spec §4.2의 JSON 스키마를 채울 수 있게 한다.

순수 함수 + 데이터 변환만 — DB · KIS API · 시간 의존성 없음.
"""

from typing import Any

from app.worker.trading.ai_advisor.base import (
    ClosingPriceAssessment,
    PullbackAssessment,
)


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
