"""TickEventEvaluator — 점심시간 진입 일시정지 게이트 검증.

운영 DB 30일 분석: 스캘핑 trade 페어가 09:30~11:00 누적 +7.33 vs 11:30 이후
누적 -8.63 으로 부호가 역전. 점심시간 저유동·저변동성 구간에서 신호 품질이
악화되므로 해당 구간 신규 진입을 일시정지한다.
"""

from app.worker.trading.strategy.scalping.tick_evaluator import _is_in_lunch_pause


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
