"""TickEventEvaluator — 점심시간 진입 일시정지 게이트 검증.

운영 DB 30일 분석: 스캘핑 trade 페어가 09:30~11:00 누적 +7.33 vs 11:30 이후
누적 -8.63 으로 부호가 역전. 점심시간 저유동·저변동성 구간에서 신호 품질이
악화되므로 해당 구간 신규 진입을 일시정지한다.
"""

from datetime import datetime
from zoneinfo import ZoneInfo

from app.worker.trading.strategy._shared.tick.tick_evaluator import (
    TickEventEvaluator,
    _is_in_lunch_pause,
)

KST = ZoneInfo("Asia/Seoul")


class TestLunchPauseWindow:
    """11:15~13:30 점심시간 신규 진입 차단 구간 판정."""

    def test_inside_window_blocks(self):
        assert _is_in_lunch_pause(1115, 1115, 1330) is True
        assert _is_in_lunch_pause(1200, 1115, 1330) is True
        assert _is_in_lunch_pause(1329, 1115, 1330) is True

    def test_before_window_passes(self):
        assert _is_in_lunch_pause(1100, 1115, 1330) is False
        assert _is_in_lunch_pause(1114, 1115, 1330) is False

    def test_end_is_exclusive(self):
        # 13:30 정각은 오후장 재개 시점 — 차단 구간에서 제외
        assert _is_in_lunch_pause(1330, 1115, 1330) is False

    def test_after_window_passes(self):
        assert _is_in_lunch_pause(1400, 1115, 1330) is False

    def test_disabled_when_zero(self):
        # start 또는 end 가 0이면 게이트 비활성 — 항상 통과
        assert _is_in_lunch_pause(1200, 0, 0) is False
        assert _is_in_lunch_pause(1200, 0, 1330) is False
        assert _is_in_lunch_pause(1200, 1115, 0) is False


class TestEvaluatorLunchPauseMethod:
    """is_in_lunch_pause 인스턴스 메서드 — 호가 폴링 등 외부에서 진입 정지 구간 조회용."""

    def test_method_reflects_window(self):
        ev = TickEventEvaluator(lunch_pause_start_hhmm=1115, lunch_pause_end_hhmm=1330)
        assert ev.is_in_lunch_pause(datetime(2026, 5, 18, 12, 0, tzinfo=KST)) is True
        assert ev.is_in_lunch_pause(datetime(2026, 5, 18, 10, 0, tzinfo=KST)) is False
        assert ev.is_in_lunch_pause(datetime(2026, 5, 18, 14, 0, tzinfo=KST)) is False

    def test_method_disabled_by_default(self):
        # 코드 기본값 0/0 — 비활성
        ev = TickEventEvaluator()
        assert ev.is_in_lunch_pause(datetime(2026, 5, 18, 12, 0, tzinfo=KST)) is False
