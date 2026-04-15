"""ScalpingMomentumEngine 의 exit 실행 체인 단위 테스트.

실제 DB/Redis/KIS 없이 mock 객체로 _execute_exit → on_exit_filled 자동 바인딩,
_force_close_all, 부분/전량 경로 분기를 검증한다.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.worker.trading.exit.schema import PartialLevel
from app.worker.trading.strategy.scalping_momentum.engine import ScalpingMomentumEngine
from app.worker.trading.strategy.scalping_momentum.partial_exit import (
    ExitSignal,
    PartialExitManager,
    PartialStage,
)


@dataclass
class FakeHolding:
    stock_code: str
    strategy_type: str
    quantity: int
    average_buy_price: float


def _make_engine() -> ScalpingMomentumEngine:
    """의존성을 전부 mock 으로 주입한 엔진 (start() 우회)."""
    db = MagicMock()
    redis = MagicMock()
    engine = ScalpingMomentumEngine(db, redis, strategy_config=None)

    # partial_manager 실사용 인스턴스 (state machine 실제 동작 확인)
    engine._partial_manager = PartialExitManager(
        levels=[
            PartialLevel(pct=0.008, sell_ratio=0.5),
            PartialLevel(pct=0.015, sell_ratio=0.3),
        ],
        trailing_pct=-0.005,
    )

    # daily_risk 는 mock — record_trade_pnl 호출 횟수만 추적
    engine._daily_risk = MagicMock()
    engine._daily_risk.record_trade_pnl = AsyncMock()
    engine._daily_risk.current_size_multiplier = MagicMock(return_value=1.0)

    # portfolio mock
    engine._portfolio = MagicMock()
    engine._portfolio.get_holdings = AsyncMock(return_value=[])

    # _execute_sell / resolve_stock_name 치환
    engine._execute_sell = AsyncMock()
    engine._kis_stock = MagicMock()
    return engine


def _make_trade(qty: int, price: int, status: str = "simulated") -> SimpleNamespace:
    return SimpleNamespace(
        quantity=qty,
        price=price,
        status=status,
        stock_name="테스트",
        error_message=None,
    )


@pytest.mark.asyncio
async def test_partial_tp1_triggers_stage_transition_only(monkeypatch):
    """1차 분할 익절 체결 → STAGE_1_DONE 전이, daily_risk 불변."""
    engine = _make_engine()
    engine._partial_manager.record_entry("005930", buy_price=1000.0, quantity=100)
    holding = FakeHolding("005930", "scalping_momentum", 100, 1000.0)

    # resolve_stock_name mock
    async def _resolve(*args, **kwargs):
        return "테스트"

    monkeypatch.setattr("app.worker.trading.strategy.scalping_momentum.engine.resolve_stock_name", _resolve)

    # 1차 매도: 원래 100주의 50% = 50주 체결
    engine._execute_sell = AsyncMock(return_value=_make_trade(qty=50, price=1008))

    signal = ExitSignal(
        stock_code="005930",
        reason="partial_tp_1",
        sell_ratio=0.5,
        current_price=1008.0,
        target_price=1008.0,
    )
    await engine._execute_exit(holding, 1008.0, signal)

    assert engine._partial_manager.get_stage("005930") == PartialStage.STAGE_1_DONE
    engine._daily_risk.record_trade_pnl.assert_not_called()
    engine._execute_sell.assert_awaited_once()


@pytest.mark.asyncio
async def test_partial_tp2_advances_to_stage2(monkeypatch):
    engine = _make_engine()
    engine._partial_manager.record_entry("005930", buy_price=1000.0, quantity=100)
    engine._partial_manager.mark_stage1_done("005930")
    holding = FakeHolding("005930", "scalping_momentum", 50, 1000.0)

    async def _resolve(*args, **kwargs):
        return "테스트"

    monkeypatch.setattr("app.worker.trading.strategy.scalping_momentum.engine.resolve_stock_name", _resolve)

    engine._execute_sell = AsyncMock(return_value=_make_trade(qty=30, price=1015))

    signal = ExitSignal(
        stock_code="005930",
        reason="partial_tp_2",
        sell_ratio=0.3,
        current_price=1015.0,
        target_price=1015.0,
    )
    await engine._execute_exit(holding, 1015.0, signal)

    assert engine._partial_manager.get_stage("005930") == PartialStage.STAGE_2_DONE
    engine._daily_risk.record_trade_pnl.assert_not_called()


@pytest.mark.asyncio
async def test_stop_loss_full_close_records_pnl_and_clears_state(monkeypatch):
    """전량 손절 → partial 상태 정리 + daily_risk.record_trade_pnl 1회 호출."""
    engine = _make_engine()
    engine._partial_manager.record_entry("005930", buy_price=1000.0, quantity=100)
    holding = FakeHolding("005930", "scalping_momentum", 100, 1000.0)

    async def _resolve(*args, **kwargs):
        return "테스트"

    monkeypatch.setattr("app.worker.trading.strategy.scalping_momentum.engine.resolve_stock_name", _resolve)

    engine._execute_sell = AsyncMock(return_value=_make_trade(qty=100, price=992))

    signal = ExitSignal(
        stock_code="005930",
        reason="stop_loss",
        sell_ratio=1.0,
        current_price=992.0,
        target_price=992.0,
    )
    await engine._execute_exit(holding, 992.0, signal)

    # 전량 청산이므로 partial 상태 정리됨
    assert engine._partial_manager.get_stage("005930") == PartialStage.NONE
    # on_exit_filled 가 pnl 기록을 호출했는지
    engine._daily_risk.record_trade_pnl.assert_awaited_once()


@pytest.mark.asyncio
async def test_trailing_stop_full_close_records_pnl(monkeypatch):
    engine = _make_engine()
    engine._partial_manager.record_entry("005930", buy_price=1000.0, quantity=100)
    engine._partial_manager.mark_stage1_done("005930")
    engine._partial_manager.mark_stage2_done("005930")
    holding = FakeHolding("005930", "scalping_momentum", 20, 1000.0)

    async def _resolve(*args, **kwargs):
        return "테스트"

    monkeypatch.setattr("app.worker.trading.strategy.scalping_momentum.engine.resolve_stock_name", _resolve)

    engine._execute_sell = AsyncMock(return_value=_make_trade(qty=20, price=1019))

    signal = ExitSignal(
        stock_code="005930",
        reason="trailing_stop",
        sell_ratio=1.0,
        current_price=1019.0,
        target_price=1019.0,
    )
    await engine._execute_exit(holding, 1019.0, signal)

    assert engine._partial_manager.get_stage("005930") == PartialStage.NONE
    engine._daily_risk.record_trade_pnl.assert_awaited_once()


@pytest.mark.asyncio
async def test_rejected_trade_does_not_record_pnl(monkeypatch):
    """거부 응답 시 on_exit_filled 호출 안됨 → daily_risk 불변."""
    engine = _make_engine()
    engine._partial_manager.record_entry("005930", buy_price=1000.0, quantity=100)
    holding = FakeHolding("005930", "scalping_momentum", 100, 1000.0)

    async def _resolve(*args, **kwargs):
        return "테스트"

    monkeypatch.setattr("app.worker.trading.strategy.scalping_momentum.engine.resolve_stock_name", _resolve)

    rejected = SimpleNamespace(quantity=100, price=0, status="rejected", stock_name="테스트", error_message="장종료")
    engine._execute_sell = AsyncMock(return_value=rejected)

    signal = ExitSignal(
        stock_code="005930",
        reason="stop_loss",
        sell_ratio=1.0,
        current_price=992.0,
        target_price=992.0,
    )
    await engine._execute_exit(holding, 992.0, signal)

    # 거부된 경우 stage 그대로, pnl 기록 없음
    assert engine._partial_manager.get_stage("005930") == PartialStage.NONE  # record_entry 로 NONE
    engine._daily_risk.record_trade_pnl.assert_not_called()


@pytest.mark.asyncio
async def test_force_close_all_eod_iterates_holdings(monkeypatch):
    engine = _make_engine()
    engine._partial_manager.record_entry("005930", buy_price=1000.0, quantity=100)
    engine._partial_manager.record_entry("000660", buy_price=2000.0, quantity=50)

    h1 = FakeHolding("005930", "scalping_momentum", 100, 1000.0)
    h2 = FakeHolding("000660", "scalping_momentum", 50, 2000.0)
    other = FakeHolding("035720", "other_strategy", 10, 50000.0)
    engine._portfolio.get_holdings = AsyncMock(return_value=[h1, h2, other])

    # 현재가 조회 mock
    engine._get_current_price = AsyncMock(side_effect=[1005, 1995])

    async def _resolve(*args, **kwargs):
        return "name"

    monkeypatch.setattr("app.worker.trading.strategy.scalping_momentum.engine.resolve_stock_name", _resolve)

    engine._execute_sell = AsyncMock(
        side_effect=[
            _make_trade(qty=100, price=1005),
            _make_trade(qty=50, price=1995),
        ]
    )

    await engine._force_close_all(reason="eod")

    # scalping_momentum 종목 2건만 매도 실행되고 other_strategy 는 건너뜀
    assert engine._execute_sell.await_count == 2
    assert engine._daily_risk.record_trade_pnl.await_count == 2


@pytest.mark.asyncio
async def test_index_crash_detection_triggers_on_threshold(monkeypatch):
    """KOSPI 등락률 -1.5% → is_index_crashing True."""
    engine = _make_engine()
    engine._index_crash_pct = -0.01

    engine._kis_stock.get_index_change_rate = AsyncMock(return_value=-1.5)  # -1.5%
    # redis cache miss
    engine._redis.get = AsyncMock(return_value=None)
    engine._redis.set = AsyncMock()

    assert await engine._is_index_crashing() is True


@pytest.mark.asyncio
async def test_index_crash_detection_false_when_flat(monkeypatch):
    engine = _make_engine()
    engine._index_crash_pct = -0.01
    engine._kis_stock.get_index_change_rate = AsyncMock(return_value=-0.5)
    engine._redis.get = AsyncMock(return_value=None)
    engine._redis.set = AsyncMock()

    assert await engine._is_index_crashing() is False


@pytest.mark.asyncio
async def test_current_entry_ratio_reflects_size_reduction():
    engine = _make_engine()
    engine._ps_max_ratio = 0.5
    engine._daily_risk.current_size_multiplier = MagicMock(return_value=0.5)
    assert engine.current_entry_ratio() == pytest.approx(0.25)
