"""trade_reconciler.reconcile_today_trades 단위 테스트.

실전 모드 전환 안전성을 위한 unconfirmed → filled 승격 동작 검증.
"""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.worker.trading.jobs.trade_reconciler import reconcile_today_trades


def _make_trade(kis_order_no: str, side: str, status: str, price: int, quantity: int):
    return SimpleNamespace(
        kis_order_no=kis_order_no,
        stock_code="005930",
        side=side,
        status=status,
        price=price,
        quantity=quantity,
        total_amount=price * quantity,
        created_at=datetime.now(timezone.utc),
    )


def _make_execution(order_no: str, price: int, quantity: int):
    return SimpleNamespace(
        order_no=order_no,
        price=price,
        quantity=quantity,
        total_amount=price * quantity,
    )


def _db_with_trades(trades):
    db = AsyncMock()
    execute_result = MagicMock()
    scalars_result = MagicMock()
    scalars_result.all = MagicMock(return_value=trades)
    execute_result.scalars = MagicMock(return_value=scalars_result)
    db.execute = AsyncMock(return_value=execute_result)
    db.commit = AsyncMock()
    return db


@pytest.mark.asyncio
async def test_unconfirmed_sell_is_promoted_when_kis_execution_matches():
    """실전에서 매도가 unconfirmed로 기록된 뒤 KIS 체결내역에 매칭되면 filled 승격."""
    trade = _make_trade("ORD123", side="sell", status="unconfirmed", price=10000, quantity=10)
    db = _db_with_trades([trade])
    kis = MagicMock()
    kis.get_executions = AsyncMock(return_value=[_make_execution("ORD123", 10050, 10)])

    updated = await reconcile_today_trades(db, kis, trading_mode="real")

    assert updated == 1
    assert trade.status == "filled"  # 승격됨
    assert trade.price == 10050
    assert trade.total_amount == 10050 * 10
    db.commit.assert_called_once()


@pytest.mark.asyncio
async def test_unconfirmed_buy_is_promoted_when_kis_execution_matches():
    """매수 unconfirmed도 동일하게 승격."""
    trade = _make_trade("ORD456", side="buy", status="unconfirmed", price=5000, quantity=20)
    db = _db_with_trades([trade])
    kis = MagicMock()
    kis.get_executions = AsyncMock(return_value=[_make_execution("ORD456", 5000, 20)])

    updated = await reconcile_today_trades(db, kis, trading_mode="real")

    assert updated == 1
    assert trade.status == "filled"


@pytest.mark.asyncio
async def test_unconfirmed_without_kis_match_stays_unconfirmed():
    """KIS 체결내역에 매칭 없으면 unconfirmed 유지."""
    trade = _make_trade("ORD999", side="sell", status="unconfirmed", price=10000, quantity=10)
    db = _db_with_trades([trade])
    kis = MagicMock()
    kis.get_executions = AsyncMock(return_value=[_make_execution("ORD_OTHER", 10000, 5)])

    updated = await reconcile_today_trades(db, kis, trading_mode="real")

    assert updated == 0
    assert trade.status == "unconfirmed"  # 승격 안 됨


@pytest.mark.asyncio
async def test_already_filled_trade_is_not_changed_when_matched_exactly():
    """이미 filled이고 가격/수량이 KIS와 같으면 변경 없음."""
    trade = _make_trade("ORD111", side="buy", status="filled", price=10000, quantity=10)
    db = _db_with_trades([trade])
    kis = MagicMock()
    kis.get_executions = AsyncMock(return_value=[_make_execution("ORD111", 10000, 10)])

    updated = await reconcile_today_trades(db, kis, trading_mode="real")

    assert updated == 0
    assert trade.status == "filled"
    db.commit.assert_not_called()


@pytest.mark.asyncio
async def test_filled_trade_gets_price_corrected_but_not_status_changed():
    """filled이지만 KIS 가격과 다르면 가격만 보정, status는 그대로."""
    trade = _make_trade("ORD222", side="buy", status="filled", price=10000, quantity=10)
    db = _db_with_trades([trade])
    kis = MagicMock()
    kis.get_executions = AsyncMock(return_value=[_make_execution("ORD222", 10100, 10)])

    updated = await reconcile_today_trades(db, kis, trading_mode="real")

    assert updated == 1
    assert trade.status == "filled"
    assert trade.price == 10100
