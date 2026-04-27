import pytest

from app.worker.trading.ai_advisor.base import (
    ClosingPriceAssessment,
    PullbackAssessment,
)
from app.worker.trading.strategy._shared.entry_context import (
    extract_score_components,
    serialize_ai_assessment,
)
from app.worker.trading.strategy.closing_price.breakout_scanner import BreakoutCandidate
from app.worker.trading.strategy.closing_price.scanner import ClosingPriceCandidate
from app.worker.trading.strategy.pullback.scanner import PullbackCandidate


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


def test_extract_closing_price_components():
    c = ClosingPriceCandidate(
        stock_code="000990",
        stock_name="DB하이텍",
        current_price=126800,
        prev_close=120000,
        today_high=127000,
        today_volume=100,
        prev_volume=200,
        volume_ratio=0.5,
        high_change_pct=0.10,
        ma120=110000,
        bb_lower=115000,
        trading_value=10_000_000_000,
        score=72.5,
        detail="",
    )

    result = extract_score_components("closing_price", c)

    assert result["volume_ratio"] == 0.5
    assert result["high_change_pct"] == 0.10
    assert result["trading_value"] == 10_000_000_000
    assert result["total_score"] == 72.5
    assert "bb_proximity" in result


def test_extract_breakout_components():
    c = BreakoutCandidate(
        stock_code="412570",
        stock_name="TIGER 2차전지",
        current_price=2590,
        prev_close=2400,
        today_high=2600,
        today_volume=1_000_000,
        prev_volume=400_000,
        volume_ratio=2.5,
        change_rate=0.079,
        high_20d=2600,
        close_vs_high=0.99,
        trading_value=5_000_000_000,
        score=88.0,
        detail="",
    )

    result = extract_score_components("breakout", c)

    assert result["change_rate"] == 0.079
    assert result["volume_ratio"] == 2.5
    assert result["close_vs_high"] == 0.99
    assert result["total_score"] == 88.0


def test_extract_pullback_components():
    c = PullbackCandidate(
        stock_code="027360",
        stock_name="아주IB투자",
        current_price=14150,
        prev_close=14000,
        today_high=14500,
        high_change_pct=0.10,
        pullback_pct=0.07,
        trading_value=200_000_000_000,
        ma5=13800.0,
        ma20=13200.0,
        score=100.0,
        detail="",
    )

    result = extract_score_components("pullback", c)

    assert result["high_change_pct"] == 0.10
    assert result["pullback_pct"] == 0.07
    assert result["trading_value"] == 200_000_000_000
    assert result["total_score"] == 100.0


def test_extract_unknown_strategy_raises():
    with pytest.raises(ValueError, match="unsupported strategy_type"):
        extract_score_components("unknown", object())


def test_extract_closing_price_rejects_wrong_candidate_type():
    bc = BreakoutCandidate(
        stock_code="412570",
        stock_name="TIGER 2차전지",
        current_price=2590,
        prev_close=2400,
        today_high=2600,
        today_volume=1_000_000,
        prev_volume=400_000,
        volume_ratio=2.5,
        change_rate=0.079,
        high_20d=2600,
        close_vs_high=0.99,
        trading_value=5_000_000_000,
        score=88.0,
        detail="",
    )
    with pytest.raises(TypeError, match="expected ClosingPriceCandidate"):
        extract_score_components("closing_price", bc)


def test_extract_breakout_rejects_wrong_candidate_type():
    pc = PullbackCandidate(
        stock_code="027360",
        stock_name="아주IB투자",
        current_price=14150,
        prev_close=14000,
        today_high=14500,
        high_change_pct=0.10,
        pullback_pct=0.07,
        trading_value=200_000_000_000,
        ma5=13800.0,
        ma20=13200.0,
        score=100.0,
        detail="",
    )
    with pytest.raises(TypeError, match="expected BreakoutCandidate"):
        extract_score_components("breakout", pc)


def test_extract_pullback_rejects_wrong_candidate_type():
    cc = ClosingPriceCandidate(
        stock_code="000990",
        stock_name="DB하이텍",
        current_price=126800,
        prev_close=120000,
        today_high=127000,
        today_volume=100,
        prev_volume=200,
        volume_ratio=0.5,
        high_change_pct=0.10,
        ma120=110000,
        bb_lower=115000,
        trading_value=10_000_000_000,
        score=72.5,
        detail="",
    )
    with pytest.raises(TypeError, match="expected PullbackCandidate"):
        extract_score_components("pullback", cc)
