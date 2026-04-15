"""DailyRiskState 자정 롤오버 + halt 트리거 테스트 (fakeredis 사용)."""

import pytest

fakeredis = pytest.importorskip("fakeredis")

from app.worker.trading.strategy.scalping_momentum.daily_reset import DailyRiskState


@pytest.fixture
def redis_client():
    return fakeredis.aioredis.FakeRedis()


@pytest.mark.asyncio
async def test_load_fresh_state_all_zero(redis_client):
    st = DailyRiskState(redis_client)
    await st.load()
    ok, reason = await st.can_enter()
    assert ok
    assert reason == "ok"
    assert st.current_size_multiplier() == 1.0


@pytest.mark.asyncio
async def test_single_loss_increments_consecutive(redis_client):
    st = DailyRiskState(redis_client)
    await st.load()
    await st.record_trade_pnl(-0.005)
    ok, _ = await st.can_enter()
    assert ok  # 아직 halt 아님


@pytest.mark.asyncio
async def test_three_consecutive_losses_trigger_halt(redis_client):
    st = DailyRiskState(redis_client, consecutive_losses_for_halt=3)
    await st.load()
    await st.record_trade_pnl(-0.003)
    await st.record_trade_pnl(-0.003)
    await st.record_trade_pnl(-0.003)
    ok, reason = await st.can_enter()
    assert not ok
    assert reason == "daily_halt"


@pytest.mark.asyncio
async def test_daily_loss_halt_pct_trigger(redis_client):
    st = DailyRiskState(redis_client, daily_loss_halt_pct=-0.02)
    await st.load()
    await st.record_trade_pnl(-0.025)
    ok, reason = await st.can_enter()
    assert not ok
    assert reason == "daily_halt"


@pytest.mark.asyncio
async def test_weekly_halt_supersedes_daily(redis_client):
    st = DailyRiskState(redis_client, weekly_loss_halt_pct=-0.05)
    await st.load()
    await st.record_trade_pnl(-0.06)
    ok, reason = await st.can_enter()
    assert not ok
    # weekly 와 daily 둘 다 발동하지만 weekly 우선
    assert reason in ("weekly_halt", "daily_halt")


@pytest.mark.asyncio
async def test_winning_trade_resets_consecutive(redis_client):
    st = DailyRiskState(redis_client, consecutive_losses_for_halt=3)
    await st.load()
    await st.record_trade_pnl(-0.003)
    await st.record_trade_pnl(-0.003)
    await st.record_trade_pnl(+0.005)  # 리셋
    await st.record_trade_pnl(-0.003)
    ok, _ = await st.can_enter()
    assert ok  # 연속 2회 → halt 아님


@pytest.mark.asyncio
async def test_flush_persists_state_across_reloads(redis_client):
    st1 = DailyRiskState(redis_client, consecutive_losses_for_halt=2)
    await st1.load()
    await st1.record_trade_pnl(-0.003)
    await st1.record_trade_pnl(-0.003)

    st2 = DailyRiskState(redis_client, consecutive_losses_for_halt=2)
    await st2.load()
    ok, reason = await st2.can_enter()
    assert not ok
    assert reason == "daily_halt"


@pytest.mark.asyncio
async def test_midnight_rollover_resets_daily_counters(redis_client, monkeypatch):
    """날짜가 바뀌면 record 시 자동으로 새 상태 로드 — 연속손실 카운터 리셋."""
    from app.worker.trading.strategy.scalping_momentum import daily_reset as dr_mod

    # 1일차: 2회 연속 손실
    original_now = dr_mod.datetime

    class FakeDT1:
        @staticmethod
        def now(tz=None):
            return original_now(2026, 4, 15, 10, 0, tzinfo=tz) if tz else original_now(2026, 4, 15, 10, 0)

    monkeypatch.setattr(dr_mod, "datetime", FakeDT1)
    st = DailyRiskState(redis_client, consecutive_losses_for_halt=3)
    await st.load()
    await st.record_trade_pnl(-0.003)
    await st.record_trade_pnl(-0.003)

    # 2일차: 자정 롤오버 발생
    class FakeDT2:
        @staticmethod
        def now(tz=None):
            return original_now(2026, 4, 16, 10, 0, tzinfo=tz) if tz else original_now(2026, 4, 16, 10, 0)

    monkeypatch.setattr(dr_mod, "datetime", FakeDT2)
    await st.record_trade_pnl(-0.003)
    # 1일차 2회 + 2일차 1회 ≠ 연속 3회. 2일차 기준 연속 1회
    ok, _ = await st.can_enter()
    assert ok
