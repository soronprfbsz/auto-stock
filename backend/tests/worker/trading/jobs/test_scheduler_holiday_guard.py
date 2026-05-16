"""scheduler 의 영업일 가드 동작 검증.

is_engine_active_hours / seconds_until_engine_active 가 한국 주말·공휴일을
스킵하는지, 그리고 다음 영업일 PRE_MARKET 으로 정확히 점프하는지 확인.
KIS 호출은 영업일 외 시간에 일어나면 abuse 차단을 부른다 — 이 가드가 무너지면
이전 사고가 재발한다.
"""

from __future__ import annotations

from datetime import datetime
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import pytest

from app.worker.trading.jobs.scheduler import (
    _catchup_selection,
    is_engine_active_hours,
    seconds_until_engine_active,
)

KST = ZoneInfo("Asia/Seoul")


def _patch_now(dt: datetime):
    """timezone.now_kst 를 고정 시각으로 패치."""
    return patch("app.common.market.timezone.now_kst", return_value=dt)


class TestIsEngineActiveHours:
    def test_weekday_within_window_is_active(self):
        # 2026-05-11 월 09:30 KST — 영업일 + 활성 시간
        with _patch_now(datetime(2026, 5, 11, 9, 30, tzinfo=KST)):
            assert is_engine_active_hours() is True

    def test_weekday_before_premarket_is_inactive(self):
        # 2026-05-11 월 08:00 KST — PRE_MARKET(08:30) 이전
        with _patch_now(datetime(2026, 5, 11, 8, 0, tzinfo=KST)):
            assert is_engine_active_hours() is False

    def test_weekday_after_window_is_inactive(self):
        # 2026-05-11 월 17:00 KST — 16:30 종료 이후
        with _patch_now(datetime(2026, 5, 11, 17, 0, tzinfo=KST)):
            assert is_engine_active_hours() is False

    def test_saturday_within_window_is_inactive(self):
        # 2026-05-09 토 10:00 KST — 시간은 활성이지만 주말
        with _patch_now(datetime(2026, 5, 9, 10, 0, tzinfo=KST)):
            assert is_engine_active_hours() is False

    def test_sunday_within_window_is_inactive(self):
        # 2026-05-10 일 14:30 KST — 어제 차단의 원인 시각대
        with _patch_now(datetime(2026, 5, 10, 14, 30, tzinfo=KST)):
            assert is_engine_active_hours() is False

    def test_kr_holiday_within_window_is_inactive(self):
        # 2026-01-01 목 10:00 KST — 신정(공휴일)
        with _patch_now(datetime(2026, 1, 1, 10, 0, tzinfo=KST)):
            assert is_engine_active_hours() is False


class TestSecondsUntilEngineActive:
    def test_today_premarket_when_before(self):
        # 월 06:00 → 같은 날 08:30 까지 = 2.5h = 9000s
        with _patch_now(datetime(2026, 5, 11, 6, 0, tzinfo=KST)):
            assert seconds_until_engine_active() == 9000

    def test_friday_after_close_jumps_to_monday(self):
        # 금 17:00 → 월 08:30. 금/토/일 = 약 64시간 (cap 24h 적용 → 86400)
        with _patch_now(datetime(2026, 5, 8, 17, 0, tzinfo=KST)):
            assert seconds_until_engine_active() == 86400  # cap

    def test_saturday_jumps_to_monday(self):
        # 토 10:00 → 월 08:30. 약 46시간 (cap 적용)
        with _patch_now(datetime(2026, 5, 9, 10, 0, tzinfo=KST)):
            assert seconds_until_engine_active() == 86400  # cap

    def test_sunday_jumps_to_monday(self):
        # 일 23:00 → 월 08:30 = 9.5시간 = 34200s (cap 미적용)
        with _patch_now(datetime(2026, 5, 10, 23, 0, tzinfo=KST)):
            assert seconds_until_engine_active() == 34200

    def test_holiday_skipped(self):
        # 2026-01-01 목(신정) 06:00 → 다음 영업일 1/2 금 08:30 = 26.5시간 (cap 86400)
        with _patch_now(datetime(2026, 1, 1, 6, 0, tzinfo=KST)):
            assert seconds_until_engine_active() == 86400  # cap


class TestCatchupSelectionHolidayGuard:
    """_catchup_selection 이 비영업일에는 대표 선정을 호출하지 않아야 한다.

    2026-05-16(토) 운영 로그에서 15:19~16:20 대표 선정이 비영업일에도 매 분
    실행됨이 확인됨 — 비영업일 가드 누락이 원인.
    """

    @pytest.mark.asyncio
    async def test_catchup_skipped_on_saturday(self):
        # 2026-05-16 토 15:20 — 시간대는 그룹1 윈도우지만 주말
        selector = AsyncMock()
        with _patch_now(datetime(2026, 5, 16, 15, 20, tzinfo=KST)):
            await _catchup_selection(selector)
        selector.select_for_group.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_catchup_skipped_on_holiday(self):
        # 2026-01-01 목(신정) 15:20 — 공휴일
        selector = AsyncMock()
        with _patch_now(datetime(2026, 1, 1, 15, 20, tzinfo=KST)):
            await _catchup_selection(selector)
        selector.select_for_group.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_catchup_runs_on_business_day(self):
        # 2026-05-11 월 15:20 — 영업일 + 그룹1 윈도우
        selector = AsyncMock()
        selector.select_for_group.return_value = 0
        with _patch_now(datetime(2026, 5, 11, 15, 20, tzinfo=KST)):
            await _catchup_selection(selector)
        selector.select_for_group.assert_awaited()
