"""DataCollector._is_trading_hours — 11:00 컷오프 윈도우 검증.

collector 의 _sync_subscription_loop 는 scalping_vwap 전용 후보 스크리닝 경로다.
scalping_vwap 의 max_entry_hhmm=11:00 이후엔 스크리닝/구독 갱신이 무의미하고
KIS rate limit 만 소모하므로, 같은 시각으로 윈도우를 끊는다 (이전엔 15:05까지였음).

다른 전략(daytrading/swing/closing_price)의 종목 구독은 _external_subscribe_loop
로 별도 유입되므로 영향 없다. 보유 종목 시세는 ws_receive_loop 가 15:30 까지
유지하므로 매도 tick 수신도 정상.
"""

from datetime import datetime
from unittest.mock import MagicMock
from zoneinfo import ZoneInfo

import pytest

from app.worker.collector.collector import DataCollector

KST = ZoneInfo("Asia/Seoul")


def _make_collector() -> DataCollector:
    return DataCollector(db=MagicMock(), redis_client=MagicMock())


def _patch_clock(monkeypatch: pytest.MonkeyPatch, *, now: datetime, business_day: bool) -> None:
    # _is_trading_hours 안에서 함수-로컬 import 하므로 원본 모듈 경로를 패치해야 한다.
    monkeypatch.setattr("app.common.market.calendar.is_kr_business_day", lambda _now: business_day)
    monkeypatch.setattr("app.common.market.timezone.now_kst", lambda: now)


@pytest.mark.parametrize(
    "hour,minute,expected",
    [
        (9, 0, True),  # 장 시작 정각
        (10, 59, True),  # 컷오프 직전
        (11, 0, False),  # 컷오프 정각 — 차단
        (11, 30, False),  # 11:00~15:05 낭비 구간
        (13, 30, False),
        (15, 5, False),
        (8, 59, False),  # 장 시작 전
    ],
)
def test_trading_hours_window(monkeypatch: pytest.MonkeyPatch, hour: int, minute: int, expected: bool) -> None:
    fake_now = datetime(2026, 5, 28, hour, minute, tzinfo=KST)  # 평일(목)
    _patch_clock(monkeypatch, now=fake_now, business_day=True)
    assert _make_collector()._is_trading_hours() is expected


def test_trading_hours_off_on_holiday(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_now = datetime(2026, 5, 28, 10, 0, tzinfo=KST)
    _patch_clock(monkeypatch, now=fake_now, business_day=False)
    assert _make_collector()._is_trading_hours() is False
