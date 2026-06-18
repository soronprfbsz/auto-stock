from datetime import datetime, timezone

import pytest

from app.common.market.index_session import IndexSession
from app.worker.trading.ai_advisor.base import (
    ClosingPriceAssessment,
    PullbackAssessment,
)
from app.worker.trading.strategy._shared.entry_context import (
    build_entry_context,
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


def test_extract_closing_price_instrumentation_fields():
    """2026-06-18 계측 추가: bb_proximity·realized_vol·ma_gap_pct 가 candidate 값으로 채워진다."""
    c = ClosingPriceCandidate(
        stock_code="005930",
        stock_name="삼성전자",
        current_price=10500,
        prev_close=10000,
        today_high=11500,
        today_volume=500,
        prev_volume=1000,
        volume_ratio=0.5,
        high_change_pct=0.15,
        ma120=9135.5,
        bb_lower=8000.0,
        trading_value=40_000_000_000,
        score=50.0,
        detail="",
        bb_proximity=0.0,
        realized_vol=0.031,
        ma_gap_pct=0.149,
    )

    result = extract_score_components("closing_price", c)

    assert result["bb_proximity"] == 0.0
    assert result["realized_vol"] == 0.031
    assert result["ma_gap_pct"] == 0.149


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


def test_build_entry_context_candidate_phase_no_ai():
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
    session = IndexSession(kospi_change_pct=-1.42, kosdaq_change_pct=-0.85)
    captured_at = datetime(2026, 4, 28, 6, 20, 0, tzinfo=timezone.utc)

    result = build_entry_context(
        strategy_type="closing_price",
        candidate=c,
        session=session,
        captured_phase="candidate",
        captured_at=captured_at,
        trading_minute_kst="15:20",
        ai_assessment=None,
    )

    assert result["captured_at"] == "2026-04-28T06:20:00+00:00"
    assert result["captured_phase"] == "candidate"
    assert result["session"] == {
        "kospi_change_pct": -1.42,
        "kosdaq_change_pct": -0.85,
        "trading_minute_kst": "15:20",
    }
    assert result["score_components"]["volume_ratio"] == 0.5
    assert result["ai"] is None
    assert result["shadow"] is None  # P3에서 채움


def test_build_entry_context_ai_pass_phase_with_assessment():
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
    session = IndexSession(kospi_change_pct=+0.30, kosdaq_change_pct=+0.10)
    a = ClosingPriceAssessment(verdict="buy_ok", reason="강한 마감", confidence=0.78, gap_up_probability="high")

    result = build_entry_context(
        strategy_type="closing_price",
        candidate=c,
        session=session,
        captured_phase="ai_pass",
        captured_at=datetime(2026, 4, 28, 6, 22, 0, tzinfo=timezone.utc),
        trading_minute_kst="15:22",
        ai_assessment=a,
    )

    assert result["ai"]["verdict"] == "buy_ok"
    assert result["ai"]["confidence"] == 0.78
    assert result["captured_phase"] == "ai_pass"
