from datetime import datetime, timezone

from app.common.market.index_session import IndexSession
from app.worker.trading.strategy.closing_price.breakout_scanner import BreakoutCandidate
from app.worker.trading.strategy.closing_price.engine import _build_candidate_context
from app.worker.trading.strategy.closing_price.scanner import ClosingPriceCandidate


def _fake_closing_candidate():
    return ClosingPriceCandidate(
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


def _fake_breakout_candidate():
    return BreakoutCandidate(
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


def _fake_session():
    return IndexSession(kospi_change_pct=-1.42, kosdaq_change_pct=-0.85)


def test_closing_price_candidate_context():
    ctx = _build_candidate_context(
        candidate=_fake_closing_candidate(),
        session=_fake_session(),
        captured_at=datetime(2026, 4, 28, 6, 20, 0, tzinfo=timezone.utc),
        trading_minute_kst="15:20",
        captured_phase="candidate",
        ai_assessment=None,
    )
    assert ctx["captured_phase"] == "candidate"
    assert ctx["session"]["kospi_change_pct"] == -1.42
    assert ctx["score_components"]["volume_ratio"] == 0.5
    assert ctx["ai"] is None


def test_breakout_candidate_context():
    ctx = _build_candidate_context(
        candidate=_fake_breakout_candidate(),
        session=_fake_session(),
        captured_at=datetime(2026, 4, 28, 6, 20, 0, tzinfo=timezone.utc),
        trading_minute_kst="15:20",
        captured_phase="candidate",
        ai_assessment=None,
    )
    assert ctx["score_components"]["change_rate"] == 0.079
    assert ctx["score_components"]["close_vs_high"] == 0.99


def test_restored_candidate_context_uses_fallback():
    """_restore_candidates_from_db()가 만드는 lightweight candidate.

    raw score 구성요소가 없으므로 score_components에 _restored 마커만 둔다.
    """

    class FakeRestored:
        stock_code = "000990"
        stock_name = "DB하이텍"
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
    assert ctx["session"]["kospi_change_pct"] == -1.42
    assert ctx["ai"] is None
