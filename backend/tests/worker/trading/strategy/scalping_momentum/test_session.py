"""SessionClassifier 경계값 테스트."""

from datetime import datetime

from app.common.market.timezone import KST
from app.worker.trading.strategy.scalping_momentum.config import EodExitConfig, SessionConfig
from app.worker.trading.strategy.scalping_momentum.session import SessionClassifier


def _sessions() -> list[SessionConfig]:
    return [
        SessionConfig(name="pre_open", start="09:00", end="09:10", volume_multiplier=None, entry_allowed=False),
        SessionConfig(name="morning", start="09:10", end="10:30", volume_multiplier=3.0, entry_allowed=True),
        SessionConfig(name="lunch", start="10:30", end="14:00", volume_multiplier=3.5, entry_allowed=True),
        SessionConfig(name="afternoon", start="14:00", end="15:00", volume_multiplier=3.0, entry_allowed=True),
        SessionConfig(name="late_close", start="15:00", end="15:20", volume_multiplier=None, entry_allowed=False),
    ]


def _at(hh: int, mm: int) -> datetime:
    return datetime(2026, 4, 15, hh, mm, tzinfo=KST)


def test_classify_pre_open_blocks_entry():
    clf = SessionClassifier(_sessions(), EodExitConfig(hour=15, minute=20))
    s = clf.classify(_at(9, 5))
    assert s.name == "pre_open"
    assert s.entry_allowed is False
    assert s.is_eod_exit_window is False


def test_classify_morning_allows_entry():
    clf = SessionClassifier(_sessions(), EodExitConfig(hour=15, minute=20))
    s = clf.classify(_at(9, 30))
    assert s.name == "morning"
    assert s.entry_allowed is True
    assert s.volume_multiplier == 3.0


def test_classify_lunch_uses_3_5_multiplier():
    clf = SessionClassifier(_sessions(), EodExitConfig(hour=15, minute=20))
    s = clf.classify(_at(12, 0))
    assert s.name == "lunch"
    assert s.volume_multiplier == 3.5
    assert s.entry_allowed is True


def test_classify_boundary_inclusive_start_exclusive_end():
    """start 는 포함, end 는 배제 — 09:10 은 morning, 10:30 은 lunch."""
    clf = SessionClassifier(_sessions(), EodExitConfig(hour=15, minute=20))
    assert clf.classify(_at(9, 10)).name == "morning"
    assert clf.classify(_at(10, 30)).name == "lunch"
    assert clf.classify(_at(14, 0)).name == "afternoon"
    assert clf.classify(_at(15, 0)).name == "late_close"


def test_classify_after_eod_flags_exit_window():
    clf = SessionClassifier(_sessions(), EodExitConfig(hour=15, minute=20))
    s = clf.classify(_at(15, 20))
    assert s.is_eod_exit_window is True
    # late_close 는 end=15:20, EOD 가 15:20 이므로 closed 세션이 됨
    assert s.name == "closed"
    assert s.entry_allowed is False


def test_classify_eod_window_disables_entry_even_in_afternoon():
    """EOD 시각을 14:00 으로 잡으면 afternoon 이어도 entry_allowed=False."""
    clf = SessionClassifier(_sessions(), EodExitConfig(hour=14, minute=0))
    s = clf.classify(_at(14, 30))
    assert s.name == "afternoon"
    assert s.is_eod_exit_window is True
    assert s.entry_allowed is False


def test_classify_outside_all_sessions_returns_closed():
    clf = SessionClassifier(_sessions(), EodExitConfig(hour=15, minute=20))
    s = clf.classify(_at(8, 30))
    assert s.name == "closed"
    assert s.entry_allowed is False
