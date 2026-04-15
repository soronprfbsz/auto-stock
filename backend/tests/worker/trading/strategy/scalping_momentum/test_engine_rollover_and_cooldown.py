"""Task #7 신규: 자정 롤오버 / prev_close 캐시 / 재진입 쿨다운 단위 테스트."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.common.market.timezone import KST
from app.external.kis.models import DailyPrice
from app.worker.trading.strategy.scalping_momentum.engine import ScalpingMomentumEngine
from app.worker.trading.strategy.scalping_momentum.partial_exit import ExitSignal


def _make_engine() -> ScalpingMomentumEngine:
    db = MagicMock()
    redis = MagicMock()
    engine = ScalpingMomentumEngine(db, redis, strategy_config=None)
    engine._daily_risk = MagicMock()
    engine._daily_risk.record_trade_pnl = AsyncMock()
    engine._daily_risk.current_size_multiplier = MagicMock(return_value=1.0)
    engine._partial_manager = MagicMock()
    engine._partial_manager.mark_stage1_done = MagicMock()
    engine._partial_manager.mark_stage2_done = MagicMock()
    engine._partial_manager.mark_closed = MagicMock()
    engine._partial_manager.clear = MagicMock()
    return engine


def _daily(high: int, close: int) -> DailyPrice:
    return DailyPrice(date="20260415", open_price=high - 50, high_price=high, low_price=high - 100, close_price=close)


# ===================================================================
# 1. prev_close 캐시 우선 경로 (get_daily_price 응답에서 동시 저장)
# ===================================================================


@pytest.mark.asyncio
async def test_preload_prior_5d_highs_also_caches_prev_close():
    """`_preload_prior_5d_highs` 가 daily[1].close_price 도 `_prev_close_cache` 에 저장."""
    engine = _make_engine()
    engine._kis_stock = MagicMock()
    engine._kis_stock.get_daily_price = AsyncMock(
        return_value=[
            _daily(high=10500, close=10480),  # daily[0] 당일 — 제외
            _daily(high=10400, close=10390),  # daily[1] 전일 — prev_close
            _daily(high=10350, close=10320),
            _daily(high=10250, close=10240),
            _daily(high=10200, close=10180),
            _daily(high=10180, close=10150),
        ]
    )

    await engine._preload_prior_5d_highs(["005930"])
    assert engine._prior_5d_high_cache["005930"] == 10400.0  # max high of daily[1:6]
    assert engine._prev_close_cache["005930"] == 10390.0  # daily[1].close


@pytest.mark.asyncio
async def test_resolve_prev_close_uses_cache_when_available():
    """`_resolve_prev_close` 가 캐시가 있으면 KIS get_price 호출하지 않음."""
    engine = _make_engine()
    engine._prev_close_cache["005930"] = 10390.0
    engine._kis_stock = MagicMock()
    engine._kis_stock.get_price = AsyncMock()

    result = await engine._resolve_prev_close("005930", current_price=10500.0)
    assert result == 10390.0
    engine._kis_stock.get_price.assert_not_awaited()


@pytest.mark.asyncio
async def test_resolve_prev_close_falls_back_to_change_price():
    """캐시 miss 시 기존 change_price 역산 경로 동작."""
    engine = _make_engine()
    engine._kis_stock = MagicMock()
    price_obj = MagicMock()
    price_obj.change_price = 100
    engine._kis_stock.get_price = AsyncMock(return_value=price_obj)

    result = await engine._resolve_prev_close("005930", current_price=10500.0)
    assert result == 10400.0
    engine._kis_stock.get_price.assert_awaited_once()


# ===================================================================
# 2. 자정 롤오버
# ===================================================================


@pytest.mark.asyncio
async def test_rollover_clears_and_reloads_when_date_changes(monkeypatch):
    engine = _make_engine()
    engine._strategy_type = "scalping_momentum"
    engine._trading_mode = "mock"
    engine._prior_5d_high_cache["005930"] = 10000.0
    engine._prev_close_cache["005930"] = 9900.0
    engine._daily_cache_date = date(2026, 4, 14)  # 어제

    reload_calls: list[list[str]] = []

    async def _fake_preload(codes):
        reload_calls.append(codes)
        engine._prior_5d_high_cache["005930"] = 10500.0  # 재로드 결과
        engine._prev_close_cache["005930"] = 10400.0

    engine._preload_prior_5d_highs = _fake_preload
    engine._load_candidate_codes = AsyncMock(return_value=["005930"])
    engine._portfolio = MagicMock()
    engine._portfolio.get_holdings = AsyncMock(return_value=[])

    # 오늘 날짜로 고정
    import app.worker.trading.strategy.scalping_momentum.engine as eng_mod

    class FakeDT:
        @staticmethod
        def now(tz=None):
            return datetime(2026, 4, 15, 9, 0, tzinfo=tz) if tz else datetime(2026, 4, 15, 9, 0)

    monkeypatch.setattr(eng_mod, "datetime", FakeDT)

    await engine._maybe_rollover_daily_cache()

    assert engine._daily_cache_date == date(2026, 4, 15)
    assert reload_calls == [["005930"]]
    assert engine._prior_5d_high_cache["005930"] == 10500.0
    assert engine._prev_close_cache["005930"] == 10400.0


@pytest.mark.asyncio
async def test_rollover_is_noop_when_date_unchanged(monkeypatch):
    engine = _make_engine()
    engine._daily_cache_date = date(2026, 4, 15)
    engine._preload_prior_5d_highs = AsyncMock()
    engine._load_candidate_codes = AsyncMock()

    import app.worker.trading.strategy.scalping_momentum.engine as eng_mod

    class FakeDT:
        @staticmethod
        def now(tz=None):
            return datetime(2026, 4, 15, 10, 0, tzinfo=tz) if tz else datetime(2026, 4, 15, 10, 0)

    monkeypatch.setattr(eng_mod, "datetime", FakeDT)

    await engine._maybe_rollover_daily_cache()
    engine._preload_prior_5d_highs.assert_not_awaited()
    engine._load_candidate_codes.assert_not_awaited()


@pytest.mark.asyncio
async def test_rollover_also_reloads_holdings(monkeypatch):
    """보유 종목도 candidate 와 합쳐 재로드 대상에 포함."""
    engine = _make_engine()
    engine._strategy_type = "scalping_momentum"
    engine._daily_cache_date = date(2026, 4, 14)

    called_with: list[list[str]] = []

    async def _fake_preload(codes):
        called_with.append(codes)

    engine._preload_prior_5d_highs = _fake_preload
    engine._load_candidate_codes = AsyncMock(return_value=["005930"])

    h_match = MagicMock(stock_code="000660", strategy_type="scalping_momentum")
    h_other = MagicMock(stock_code="035720", strategy_type="scalping")
    engine._portfolio = MagicMock()
    engine._portfolio.get_holdings = AsyncMock(return_value=[h_match, h_other])

    import app.worker.trading.strategy.scalping_momentum.engine as eng_mod

    class FakeDT:
        @staticmethod
        def now(tz=None):
            return datetime(2026, 4, 15, 9, 0, tzinfo=tz) if tz else datetime(2026, 4, 15, 9, 0)

    monkeypatch.setattr(eng_mod, "datetime", FakeDT)

    await engine._maybe_rollover_daily_cache()
    assert called_with == [["000660", "005930"]]  # sorted(set(...))


# ===================================================================
# 3. 재진입 쿨다운
# ===================================================================


def test_can_open_position_allows_when_no_cooldown():
    engine = _make_engine()
    ok, reason = engine._can_open_position("005930")
    assert ok is True
    assert reason == "ok"


def test_can_open_position_blocks_during_active_cooldown():
    engine = _make_engine()
    engine._reentry_block_until["005930"] = datetime.now(timezone.utc) + timedelta(minutes=10)
    ok, reason = engine._can_open_position("005930")
    assert ok is False
    assert "재진입 대기" in reason


def test_can_open_position_allows_after_cooldown_expired():
    engine = _make_engine()
    engine._reentry_block_until["005930"] = datetime.now(timezone.utc) - timedelta(minutes=1)
    ok, _ = engine._can_open_position("005930")
    assert ok is True


def test_record_exit_for_cooldown_skipped_for_partial_tp():
    engine = _make_engine()
    engine._record_exit_for_cooldown("005930", "partial_tp_1", pnl_pct=None)
    assert "005930" not in engine._reentry_block_until


def test_record_exit_for_cooldown_skipped_for_trailing_stop():
    engine = _make_engine()
    engine._record_exit_for_cooldown("005930", "trailing_stop", pnl_pct=0.01)
    assert "005930" not in engine._reentry_block_until


def test_record_exit_for_cooldown_skipped_for_winning_trade():
    """손실 청산이어도 최종 pnl 양수면 쿨다운 면제."""
    engine = _make_engine()
    engine._record_exit_for_cooldown("005930", "stop_loss", pnl_pct=0.005)
    assert "005930" not in engine._reentry_block_until


def test_record_exit_for_cooldown_stop_loss_uses_15min():
    engine = _make_engine()
    engine._stop_loss_reentry_cooldown_min = 15
    engine._record_exit_for_cooldown("005930", "stop_loss", pnl_pct=-0.008)
    blocked_until = engine._reentry_block_until["005930"]
    delta = (blocked_until - datetime.now(timezone.utc)).total_seconds() / 60
    assert 14 <= delta <= 16


def test_record_exit_for_cooldown_time_exit_uses_short_cooldown():
    engine = _make_engine()
    engine._fast_fail_reentry_cooldown_min = 3
    engine._record_exit_for_cooldown("005930", "time_exit:20.0m", pnl_pct=-0.002)
    blocked_until = engine._reentry_block_until["005930"]
    delta = (blocked_until - datetime.now(timezone.utc)).total_seconds() / 60
    assert 2 <= delta <= 4


def test_record_exit_for_cooldown_signal_exit_uses_short_cooldown():
    engine = _make_engine()
    engine._fast_fail_reentry_cooldown_min = 3
    engine._record_exit_for_cooldown("005930", "signal_exit_volume_dryup", pnl_pct=-0.003)
    blocked_until = engine._reentry_block_until["005930"]
    delta = (blocked_until - datetime.now(timezone.utc)).total_seconds() / 60
    assert 2 <= delta <= 4


def test_stock_lock_returns_same_instance_per_code():
    engine = _make_engine()
    lock1 = engine._get_stock_lock("005930")
    lock2 = engine._get_stock_lock("005930")
    lock3 = engine._get_stock_lock("000660")
    assert lock1 is lock2
    assert lock1 is not lock3


@pytest.mark.asyncio
async def test_on_exit_filled_registers_cooldown_on_full_close():
    """on_exit_filled 가 stop_loss 전량 청산 시 쿨다운까지 자동 등록."""
    engine = _make_engine()
    engine._stop_loss_reentry_cooldown_min = 15

    signal = ExitSignal(
        stock_code="005930",
        reason="stop_loss",
        sell_ratio=1.0,
        current_price=990.0,
        target_price=990.0,
    )
    await engine.on_exit_filled(signal, pnl_pct=-0.01, full_close=True)
    assert "005930" in engine._reentry_block_until


@pytest.mark.asyncio
async def test_on_exit_filled_no_cooldown_on_partial():
    engine = _make_engine()
    signal = ExitSignal(
        stock_code="005930",
        reason="partial_tp_1",
        sell_ratio=0.5,
        current_price=1008.0,
        target_price=1008.0,
    )
    await engine.on_exit_filled(signal, pnl_pct=None, full_close=False)
    assert "005930" not in engine._reentry_block_until
