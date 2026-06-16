"""데이트레이딩 스캔 허용 구간(_in_scan_window) 테스트.

회귀 방지: 스캔 상한이 리터럴(14:30)로 하드코딩돼 pullback_end(DB)와 드리프트하면
진입 불가 구간(13:00~14:00)에 KIS REST 폴링·콜렉터 구독이 낭비된다(2026-06-16).
상한이 pullback_end에 자동 정렬되는지 못박는다.
"""

from app.worker.trading.strategy.daytrading.engine import DayTradingEngine


def _engine(pullback_end: tuple[int, int], blackouts=None) -> DayTradingEngine:
    """무거운 __init__ 우회 — _in_scan_window 가 보는 필드만 세팅."""
    e = object.__new__(DayTradingEngine)
    e._pb_end = pullback_end
    e._entry_blackouts = blackouts or []
    return e


def _m(h: int, m: int) -> int:
    return h * 60 + m


def test_scan_allowed_from_open_until_pullback_end():
    e = _engine(pullback_end=(13, 0))
    assert e._in_scan_window(_m(9, 0)) is True  # OR 관찰 시작
    assert e._in_scan_window(_m(12, 59)) is True  # 진입창 마지막 직전


def test_scan_blocked_at_and_after_pullback_end():
    """pullback_end(13:00) 이후엔 스캔 차단 — 핵심 회귀 케이스."""
    e = _engine(pullback_end=(13, 0))
    assert e._in_scan_window(_m(13, 0)) is False  # 경계는 반개구간이라 제외
    assert e._in_scan_window(_m(13, 30)) is False  # 13:00~14:00 낭비 구간
    assert e._in_scan_window(_m(14, 0)) is False


def test_scan_window_tracks_config_not_literal():
    """pullback_end 를 14:30 으로 두면 14:00 도 허용 — 상한이 config 추종."""
    e = _engine(pullback_end=(14, 30))
    assert e._in_scan_window(_m(13, 30)) is True
    assert e._in_scan_window(_m(14, 29)) is True
    assert e._in_scan_window(_m(14, 30)) is False


def test_scan_blocked_before_open():
    e = _engine(pullback_end=(13, 0))
    assert e._in_scan_window(_m(8, 59)) is False


def test_blackout_excluded_within_window():
    """pullback_end 가 blackout 보다 늦어도 blackout 구간은 스캔 제외."""
    e = _engine(pullback_end=(14, 30), blackouts=[((14, 0), (15, 0))])
    assert e._in_scan_window(_m(13, 59)) is True
    assert e._in_scan_window(_m(14, 0)) is False  # blackout 진입
    assert e._in_scan_window(_m(14, 30)) is False  # window 상한 + blackout 둘 다
