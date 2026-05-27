"""시초가 추세 게이트 warmup 헬퍼 `is_in_open_warmup` 검증.

09:00~09:30 한정 [GE] cf.py 분석에서 day/5min_downtrend·strength_low·below_vwap_day가
모두 막은 틱 평균 +(과차단) 확인 → 해당 시간대엔 게이트 skip하도록 helper 도입.
"""

from datetime import datetime, timedelta, timezone

from app.worker.trading.strategy._shared.tick.tick_evaluator import TickEventEvaluator

KST = timezone(timedelta(hours=9))


def _ev(warmup_min: int) -> TickEventEvaluator:
    return TickEventEvaluator(trend_gate_warmup_min=warmup_min)


class TestIsInOpenWarmup:
    def test_disabled_when_zero(self):
        ev = _ev(0)
        # warmup_min=0 → 어떤 시각이든 항상 False (게이트 그대로 작동)
        assert ev.is_in_open_warmup(datetime(2026, 5, 26, 9, 15, tzinfo=KST)) is False
        assert ev.is_in_open_warmup(datetime(2026, 5, 26, 9, 0, tzinfo=KST)) is False
        assert ev.is_in_open_warmup(datetime(2026, 5, 26, 14, 0, tzinfo=KST)) is False

    def test_warmup_window_30min(self):
        ev = _ev(30)
        # 09:00:00 ~ 09:29:59 = True
        assert ev.is_in_open_warmup(datetime(2026, 5, 26, 9, 0, tzinfo=KST)) is True
        assert ev.is_in_open_warmup(datetime(2026, 5, 26, 9, 15, tzinfo=KST)) is True
        assert ev.is_in_open_warmup(datetime(2026, 5, 26, 9, 29, tzinfo=KST)) is True
        # 09:30:00 = False (경계 제외)
        assert ev.is_in_open_warmup(datetime(2026, 5, 26, 9, 30, tzinfo=KST)) is False
        # 09:30 이후 = False
        assert ev.is_in_open_warmup(datetime(2026, 5, 26, 10, 15, tzinfo=KST)) is False
        assert ev.is_in_open_warmup(datetime(2026, 5, 26, 14, 0, tzinfo=KST)) is False
        # 시초가 이전 = False
        assert ev.is_in_open_warmup(datetime(2026, 5, 26, 8, 59, tzinfo=KST)) is False
        assert ev.is_in_open_warmup(datetime(2026, 5, 26, 8, 30, tzinfo=KST)) is False

    def test_warmup_window_10min(self):
        ev = _ev(10)
        # 09:09 = True (10분 미만)
        assert ev.is_in_open_warmup(datetime(2026, 5, 26, 9, 9, tzinfo=KST)) is True
        # 09:10 = False
        assert ev.is_in_open_warmup(datetime(2026, 5, 26, 9, 10, tzinfo=KST)) is False
        assert ev.is_in_open_warmup(datetime(2026, 5, 26, 9, 15, tzinfo=KST)) is False

    def test_configure_runtime_injection(self):
        # 런타임에 DB config로 주입 가능해야 함
        ev = _ev(0)
        assert ev.is_in_open_warmup(datetime(2026, 5, 26, 9, 15, tzinfo=KST)) is False
        ev.configure_screening(trend_gate_warmup_min=30)
        assert ev.is_in_open_warmup(datetime(2026, 5, 26, 9, 15, tzinfo=KST)) is True
        ev.configure_screening(trend_gate_warmup_min=0)
        assert ev.is_in_open_warmup(datetime(2026, 5, 26, 9, 15, tzinfo=KST)) is False
