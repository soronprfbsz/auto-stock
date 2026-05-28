"""TickEventEvaluator — 오전 진입창 마감(max_entry_hhmm) 게이트 검증.

scalping_vwap 은 오전 한정 전략으로 strategy_config.scalping_vwap.max_entry_hhmm=1100
이후 신규 진입을 차단한다. 호가 폴링·스크리닝 등 진입 평가 부수 작업도 같은 시각에
멈춰 KIS rate limit 낭비(11:00~15:05)를 제거하기 위해 is_after_max_entry 메서드를
public 으로 노출했다.
"""

from datetime import datetime
from zoneinfo import ZoneInfo

from app.worker.trading.strategy._shared.tick.tick_evaluator import (
    TickEventEvaluator,
    _is_after_morning,
)

KST = ZoneInfo("Asia/Seoul")


class TestAfterMorningWindow:
    """_is_after_morning 헬퍼 — 진입창 마감 시각 이후 판정."""

    def test_after_cutoff_blocks(self):
        assert _is_after_morning(1100, 1100) is True
        assert _is_after_morning(1130, 1100) is True
        assert _is_after_morning(1500, 1100) is True

    def test_before_cutoff_passes(self):
        assert _is_after_morning(1059, 1100) is False
        assert _is_after_morning(900, 1100) is False

    def test_start_is_inclusive(self):
        # 11:00 정각은 진입 차단 시점 — 차단 구간에 포함
        assert _is_after_morning(1100, 1100) is True

    def test_disabled_when_zero(self):
        # max_entry_hhmm=0 이면 게이트 비활성 — 항상 통과 (종일 진입 전략)
        assert _is_after_morning(1200, 0) is False
        assert _is_after_morning(1500, 0) is False
        assert _is_after_morning(2300, 0) is False


class TestEvaluatorAfterMaxEntryMethod:
    """is_after_max_entry 인스턴스 메서드 — 호가 폴링 등 외부 게이팅용."""

    def test_method_reflects_window(self):
        ev = TickEventEvaluator(max_entry_hhmm=1100)
        assert ev.is_after_max_entry(datetime(2026, 5, 28, 10, 59, tzinfo=KST)) is False
        assert ev.is_after_max_entry(datetime(2026, 5, 28, 11, 0, tzinfo=KST)) is True
        assert ev.is_after_max_entry(datetime(2026, 5, 28, 14, 30, tzinfo=KST)) is True

    def test_method_disabled_by_default(self):
        # 코드 기본값 0 — 비활성 (종일 진입 가능)
        ev = TickEventEvaluator()
        assert ev.is_after_max_entry(datetime(2026, 5, 28, 11, 30, tzinfo=KST)) is False
        assert ev.is_after_max_entry(datetime(2026, 5, 28, 14, 30, tzinfo=KST)) is False
