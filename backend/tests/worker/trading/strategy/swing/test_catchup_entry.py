"""SwingEngine._catchup_entry_on_start 단위 테스트.

매수 윈도우(09:45~10:30)를 놓친 케이스에서 14:00 이전이면 1회 catchup 매수
시도. 정상 시작(<09:45) / 너무 늦은 시작(≥14:00) / 비영업일 / 이미 시도된
당일은 발동하지 않는다.
"""

from __future__ import annotations

from datetime import datetime
from unittest.mock import AsyncMock

import pytest

from app.common.market.timezone import KST
from app.worker.trading.strategy.swing.engine import (
    _SWING_CATCHUP_END_MIN,
    _SWING_ENTRY_END_MIN,
    _SWING_ENTRY_START_MIN,
    SwingEngine,
)


def _make_engine(*, is_rsi_momentum: bool = False, is_ma20_pullback: bool = False) -> SwingEngine:
    eng = SwingEngine.__new__(SwingEngine)
    eng._is_rsi_momentum = is_rsi_momentum
    eng._is_ma20_pullback = is_ma20_pullback
    if is_rsi_momentum:
        eng._strategy_type = "swing_rsi_momentum"
    elif is_ma20_pullback:
        eng._strategy_type = "swing_ma20_pullback"
    else:
        eng._strategy_type = "swing"
    eng._entry_attempted_today = ""
    eng._conditional_entry = AsyncMock()
    eng._rsi_momentum_entry = AsyncMock()
    eng._ma20_pullback_entry = AsyncMock()
    eng._check_emergency_stop = AsyncMock()
    return eng


@pytest.mark.asyncio
async def test_catchup_window_constants_match_intended_times():
    """09:45 / 10:30 / 14:00 정확히 매핑."""
    assert _SWING_ENTRY_START_MIN == 9 * 60 + 45
    assert _SWING_ENTRY_END_MIN == 10 * 60 + 30
    assert _SWING_CATCHUP_END_MIN == 14 * 60


@pytest.mark.asyncio
async def test_catchup_skipped_on_normal_start_before_window(monkeypatch):
    """09:30 시작 — 매수 윈도우 전이라 catchup 안 함 (메인 루프가 처리)."""
    eng = _make_engine()
    fake_now = datetime(2026, 4, 30, 9, 30, tzinfo=KST)
    monkeypatch.setattr("app.worker.trading.strategy.swing.engine.datetime", _DateMock(fake_now))
    monkeypatch.setattr("app.worker.trading.strategy.swing.engine.is_kr_business_day", lambda _now: True)

    await eng._catchup_entry_on_start()

    eng._conditional_entry.assert_not_called()
    eng._check_emergency_stop.assert_not_called()
    assert eng._entry_attempted_today == ""


@pytest.mark.asyncio
async def test_catchup_fires_inside_entry_window(monkeypatch):
    """09:50 시작 — 윈도우 내 catchup 즉시 발동 (메인 루프 첫 사이클 도달 전 보강)."""
    eng = _make_engine()
    fake_now = datetime(2026, 4, 30, 9, 50, tzinfo=KST)
    monkeypatch.setattr("app.worker.trading.strategy.swing.engine.datetime", _DateMock(fake_now))
    monkeypatch.setattr("app.worker.trading.strategy.swing.engine.is_kr_business_day", lambda _now: True)

    await eng._catchup_entry_on_start()

    eng._check_emergency_stop.assert_awaited_once()
    eng._conditional_entry.assert_awaited_once()
    assert eng._entry_attempted_today == "2026-04-30"


@pytest.mark.asyncio
async def test_catchup_fires_ma20_pullback_entry(monkeypatch):
    """ma20_pullback 엔진의 catchup은 _ma20_pullback_entry를 호출한다 (rsi/공시 분기와 독립)."""
    eng = _make_engine(is_ma20_pullback=True)
    fake_now = datetime(2026, 4, 30, 9, 50, tzinfo=KST)
    monkeypatch.setattr("app.worker.trading.strategy.swing.engine.datetime", _DateMock(fake_now))
    monkeypatch.setattr("app.worker.trading.strategy.swing.engine.is_kr_business_day", lambda _now: True)

    await eng._catchup_entry_on_start()

    eng._ma20_pullback_entry.assert_awaited_once()
    eng._rsi_momentum_entry.assert_not_called()
    eng._conditional_entry.assert_not_called()
    assert eng._entry_attempted_today == "2026-04-30"


@pytest.mark.asyncio
async def test_catchup_fires_after_window_before_2pm(monkeypatch):
    """11:00 시작 — 윈도우 끝(10:30) 지났지만 14:00 이전이라 catchup 발동."""
    eng = _make_engine()
    fake_now = datetime(2026, 4, 30, 11, 0, tzinfo=KST)
    monkeypatch.setattr("app.worker.trading.strategy.swing.engine.datetime", _DateMock(fake_now))
    monkeypatch.setattr("app.worker.trading.strategy.swing.engine.is_kr_business_day", lambda _now: True)

    await eng._catchup_entry_on_start()

    eng._conditional_entry.assert_awaited_once()
    assert eng._entry_attempted_today == "2026-04-30"


@pytest.mark.asyncio
async def test_catchup_fires_at_13h_within_extended_window(monkeypatch):
    """13:00 시작 — 12:00 이후라도 14:00 이전이면 catchup 시도 (확장된 윈도우)."""
    eng = _make_engine()
    fake_now = datetime(2026, 4, 30, 13, 0, tzinfo=KST)
    monkeypatch.setattr("app.worker.trading.strategy.swing.engine.datetime", _DateMock(fake_now))
    monkeypatch.setattr("app.worker.trading.strategy.swing.engine.is_kr_business_day", lambda _now: True)

    await eng._catchup_entry_on_start()

    eng._conditional_entry.assert_awaited_once()
    assert eng._entry_attempted_today == "2026-04-30"


@pytest.mark.asyncio
async def test_catchup_skipped_after_2pm(monkeypatch):
    """14:30 시작 — 청산 체크 시간대 진입, catchup 안 함 (다음 날로 이월)."""
    eng = _make_engine()
    fake_now = datetime(2026, 4, 30, 14, 30, tzinfo=KST)
    monkeypatch.setattr("app.worker.trading.strategy.swing.engine.datetime", _DateMock(fake_now))
    monkeypatch.setattr("app.worker.trading.strategy.swing.engine.is_kr_business_day", lambda _now: True)

    await eng._catchup_entry_on_start()

    eng._conditional_entry.assert_not_called()
    assert eng._entry_attempted_today == ""


@pytest.mark.asyncio
async def test_catchup_skipped_when_already_attempted(monkeypatch):
    """그 날 이미 _entry_attempted_today 가 마킹돼 있으면 catchup 안 함 (idempotent)."""
    eng = _make_engine()
    eng._entry_attempted_today = "2026-04-30"
    fake_now = datetime(2026, 4, 30, 11, 0, tzinfo=KST)
    monkeypatch.setattr("app.worker.trading.strategy.swing.engine.datetime", _DateMock(fake_now))
    monkeypatch.setattr("app.worker.trading.strategy.swing.engine.is_kr_business_day", lambda _now: True)

    await eng._catchup_entry_on_start()

    eng._conditional_entry.assert_not_called()


@pytest.mark.asyncio
async def test_catchup_skipped_on_non_business_day(monkeypatch):
    eng = _make_engine()
    fake_now = datetime(2026, 4, 30, 11, 0, tzinfo=KST)
    monkeypatch.setattr("app.worker.trading.strategy.swing.engine.datetime", _DateMock(fake_now))
    monkeypatch.setattr("app.worker.trading.strategy.swing.engine.is_kr_business_day", lambda _now: False)

    await eng._catchup_entry_on_start()

    eng._conditional_entry.assert_not_called()


@pytest.mark.asyncio
async def test_catchup_calls_rsi_momentum_entry_for_rsi_engine(monkeypatch):
    """is_rsi_momentum 엔진은 _rsi_momentum_entry 사용 (긴급 손절 호출 없음)."""
    eng = _make_engine(is_rsi_momentum=True)
    fake_now = datetime(2026, 4, 30, 10, 50, tzinfo=KST)
    monkeypatch.setattr("app.worker.trading.strategy.swing.engine.datetime", _DateMock(fake_now))
    monkeypatch.setattr("app.worker.trading.strategy.swing.engine.is_kr_business_day", lambda _now: True)

    await eng._catchup_entry_on_start()

    eng._rsi_momentum_entry.assert_awaited_once()
    eng._conditional_entry.assert_not_called()
    eng._check_emergency_stop.assert_not_called()


class _DateMock:
    """engine 의 `datetime.now(KST)` 만 fake_now 로 고정 — 다른 메서드는 원본 위임."""

    def __init__(self, fake_now: datetime) -> None:
        self._now = fake_now

    def now(self, tz=None):
        return self._now if tz is None else self._now.astimezone(tz)

    def __getattr__(self, name):
        from datetime import datetime as _dt

        return getattr(_dt, name)
