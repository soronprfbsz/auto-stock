from datetime import datetime, timezone

from app.common.market.index_session import IndexSession
from app.worker.trading.strategy.pullback.engine import _build_candidate_context
from app.worker.trading.strategy.pullback.scanner import PullbackCandidate


def _fake_pullback_candidate():
    return PullbackCandidate(
        stock_code="027360",
        stock_name="아주IB투자",
        current_price=14150,
        prev_close=14000,
        today_high=14500,
        high_change_pct=0.10,
        pullback_pct=0.07,
        trading_value=200_000_000_000,
        ma5=13800.0,  # required by dataclass; not surfaced in score_components
        ma20=13200.0,  # required by dataclass; not surfaced in score_components
        score=100.0,
        detail="",
    )


def _fake_session():
    return IndexSession(kospi_change_pct=+0.30, kosdaq_change_pct=+0.10)


def test_pullback_candidate_context():
    ctx = _build_candidate_context(
        candidate=_fake_pullback_candidate(),
        session=_fake_session(),
        captured_at=datetime(2026, 4, 28, 6, 20, 0, tzinfo=timezone.utc),
        trading_minute_kst="15:20",
        captured_phase="candidate",
        ai_assessment=None,
    )
    assert ctx["captured_phase"] == "candidate"
    assert ctx["score_components"]["high_change_pct"] == 0.10
    assert ctx["score_components"]["pullback_pct"] == 0.07
    assert ctx["session"]["kospi_change_pct"] == +0.30
    assert ctx["ai"] is None


def test_restored_candidate_context_uses_fallback():
    """_restore_candidates_from_db()가 만드는 lightweight candidate."""

    class FakeRestored:
        stock_code = "027360"
        stock_name = "아주IB투자"
        score = 88.0
        detail = ""

    ctx = _build_candidate_context(
        candidate=FakeRestored(),
        session=_fake_session(),
        captured_at=datetime(2026, 4, 28, 6, 20, 0, tzinfo=timezone.utc),
        trading_minute_kst="15:20",
        captured_phase="entry_approved",
        ai_assessment=None,
    )
    assert ctx["score_components"] == {"total_score": 88.0, "_restored": True}
    assert ctx["captured_phase"] == "entry_approved"
    assert ctx["session"]["kospi_change_pct"] == +0.30
