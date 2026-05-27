"""tick_entry 의 entry_time stale 버그 회귀 테스트.

5/8 11:14 모베이스전자 / 11:44 현대무벡스 / 11:51 휴림로봇 — 매수 직후
0초에 BE+/timeout 청산 발동 사고. 원인: tick_entry.try_enter 함수 시작
시점에 캡처한 `now` 를 register_entry 시점까지 그대로 사용 → KIS rate limit
retry 등으로 try_enter 가 90s+ 걸리면 entry_time 이 처음부터 stale 상태.

Fix: register_entry 직전에 datetime.now(KST) 로 entry_time 재캡처.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.common.market.timezone import KST
from app.worker.trading.strategy._shared.tick.tick_entry import TickEntryExecutor
from app.worker.trading.strategy._shared.tick.tick_exit_rules import TickExitRules


class _FakeEvent:
    """SignalEvent 최소 mock — primary_signal/price/stock_code 노출."""

    def __init__(self, signal: str = "tick_impulse", price: float = 10000.0, stock_code: str = "005930") -> None:
        self.price = price
        self.signals = [signal]
        self.stock_code = stock_code

    def primary_signal(self) -> str:
        return self.signals[0]


@pytest.mark.asyncio
async def test_register_entry_uses_fresh_time_after_async_delay(monkeypatch):
    """try_enter 가 90s+ 걸리는 환경에서도 entry_time 은 register 시점 기준이어야 한다.

    Bug 재현: execute_buy 호출 사이에 90s 지연 simulate.
    Fix 검증: register_entry 시점의 entry_time 이 try_enter 시작 시각이 아니라
    register 시점에 가까워야 한다.
    """

    # resolve_stock_name 을 stub 으로 대체 — 실제 DB 미의존
    async def _fake_resolve(_db, code, _kis):
        return f"테스트{code}"

    monkeypatch.setattr("app.common.stock.resolver.resolve_stock_name", _fake_resolve)

    rules = TickExitRules()
    cb = MagicMock()
    cb.can_enter = MagicMock(return_value=True)
    cb.record_entry = MagicMock()

    portfolio = MagicMock()
    portfolio.get_holding = AsyncMock(return_value=None)
    portfolio.get_holdings_count = AsyncMock(return_value=0)
    portfolio.update_after_buy = AsyncMock()

    capital_manager = MagicMock()
    capital_manager.calculate_quantity_progressive = AsyncMock(return_value=(10, 100000))
    capital_manager.reserve = AsyncMock()

    # KIS rate limit retry 등을 시뮬: execute_buy 가 90s+ 걸리는 것처럼 sleep
    async def slow_execute_buy(**_kwargs):
        await asyncio.sleep(0.05)  # 짧게 대신 — 실제로는 90s+ 가능. 시간 비교는 monotonic 으로.
        return SimpleNamespace(
            status="filled",
            price=10000,
            quantity=10,
            error_message=None,
            trading_mode="mock",
        )

    order_gateway = MagicMock()
    order_gateway.execute_buy = slow_execute_buy

    executor = TickEntryExecutor(
        exit_rules=rules,
        circuit_breaker=cb,
    )

    db = MagicMock()
    db.commit = AsyncMock()

    event = _FakeEvent(signal="tick_impulse", price=10000.0, stock_code="005930")

    t0 = datetime.now(KST)
    success = await executor.try_enter(
        event=event,
        portfolio=portfolio,
        capital_manager=capital_manager,
        order_gateway=order_gateway,
        kis_stock=None,
        db=db,
        max_holdings=3,
        strategy_type="scalping",
    )
    t1 = datetime.now(KST)

    assert success is True
    assert rules.has_entry("005930")
    state = rules._entries["005930"]

    # 핵심 검증: entry_time 이 try_enter 시작(t0) 이 아니라 register 시점(~t1) 에 가까워야.
    elapsed_from_t0 = (state.entry_time - t0).total_seconds()
    elapsed_from_t1 = (t1 - state.entry_time).total_seconds()
    # entry_time 은 t0 (시작) 보다 한참 이후 + t1 (현재) 직전 사이
    assert elapsed_from_t0 >= 0.04, (
        f"entry_time 이 try_enter 시작 시점에 너무 가깝다 (stale 의심). "
        f"elapsed={elapsed_from_t0}s, 기대 ≥ 0.04s (slow_execute_buy 의 sleep 시간)"
    )
    # entry_time 이 t1 보다 미래는 아니어야 (현실 시각)
    assert elapsed_from_t1 >= 0
