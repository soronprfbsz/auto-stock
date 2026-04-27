from app.worker.trading.ai_advisor.base import (
    ClosingPriceAssessment,
    PullbackAssessment,
)
from app.worker.trading.strategy._shared.entry_context import (
    serialize_ai_assessment,
)


def test_serialize_closing_price_assessment():
    a = ClosingPriceAssessment(verdict="buy_ok", reason="강한 마감", confidence=0.78, gap_up_probability="high")

    result = serialize_ai_assessment(a)

    assert result == {
        "verdict": "buy_ok",
        "confidence": 0.78,
        "reason": "강한 마감",
        "extra": {"gap_up_probability": "high"},
    }


def test_serialize_pullback_assessment():
    a = PullbackAssessment(verdict="buy_ok", reason="2차 눌림 후 반등 확인", bounce_score=82, confidence=0.71)

    result = serialize_ai_assessment(a)

    assert result == {
        "verdict": "buy_ok",
        "confidence": 0.71,
        "reason": "2차 눌림 후 반등 확인",
        "extra": {"bounce_score": 82},
    }


def test_serialize_none_returns_none():
    assert serialize_ai_assessment(None) is None
