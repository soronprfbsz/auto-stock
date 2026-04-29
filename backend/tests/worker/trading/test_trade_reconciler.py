"""trade_reconciler 단위 테스트.

- reconcile_today_trades: KIS 체결가/수량 보정 + unconfirmed → filled 승격
- void_unfilled_buys: KIS 잔고에 반영되지 않은 매수 Trade 강등
"""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.worker.trading.jobs.trade_reconciler import reconcile_today_trades, void_unfilled_buys


def _make_trade(
    kis_order_no: str,
    side: str,
    status: str,
    price: int,
    quantity: int,
    *,
    stock_code: str = "005930",
    strategy_type: str = "scalping",
    created_at: datetime | None = None,
    error_message: str | None = None,
):
    return SimpleNamespace(
        kis_order_no=kis_order_no,
        stock_code=stock_code,
        stock_name="삼성전자",
        strategy_type=strategy_type,
        side=side,
        status=status,
        price=price,
        quantity=quantity,
        total_amount=price * quantity,
        created_at=created_at or datetime.now(timezone.utc),
        error_message=error_message,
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


# ── void_unfilled_buys ───────────────────────────────────────


def _balance_with(codes: list[str]):
    items = [SimpleNamespace(stock_code=c) for c in codes]
    return SimpleNamespace(items=items)


def _kis_with_balance(codes: list[str]):
    kis = MagicMock()
    kis.get_balance = AsyncMock(return_value=_balance_with(codes))
    return kis


def _db_for_void(trades):
    """void_unfilled_buys용 mock — Trade select + ScanDetail update 둘 다 처리."""
    db = AsyncMock()
    scalars_result = MagicMock()
    scalars_result.all = MagicMock(return_value=trades)
    select_result = MagicMock()
    select_result.scalars = MagicMock(return_value=scalars_result)

    update_result = MagicMock()
    update_result.rowcount = 0

    async def _execute(stmt):
        # stmt가 Select면 trades 반환, Update면 update_result 반환
        from sqlalchemy.sql.dml import Update

        if isinstance(stmt, Update):
            return update_result
        return select_result

    db.execute = AsyncMock(side_effect=_execute)
    db.commit = AsyncMock()
    return db


@pytest.mark.asyncio
async def test_void_demotes_buy_when_not_in_kis_balance():
    """매수 후 충분히 경과 + KIS 잔고에 없음 → rejected 강등."""
    old = datetime.now(timezone.utc) - timedelta(minutes=10)
    trade = _make_trade(
        "ORD300", side="buy", status="filled", price=10000, quantity=10, stock_code="222080", created_at=old
    )
    db = _db_for_void([trade])
    kis = _kis_with_balance(["047040"])  # 다른 종목만 잔고에 있음

    voided = await void_unfilled_buys(db, kis, trading_mode="mock")

    assert voided == 1
    assert trade.status == "rejected"
    assert "KIS 잔고 미반영" in (trade.error_message or "")
    db.commit.assert_called_once()


@pytest.mark.asyncio
async def test_void_skips_when_stock_in_kis_balance():
    """KIS 잔고에 종목이 존재하면 강등하지 않음 (holding_sync가 수량 매칭)."""
    old = datetime.now(timezone.utc) - timedelta(minutes=10)
    trade = _make_trade(
        "ORD301", side="buy", status="filled", price=10000, quantity=10, stock_code="047040", created_at=old
    )
    db = _db_for_void([trade])
    kis = _kis_with_balance(["047040"])  # 같은 종목 잔고에 있음

    voided = await void_unfilled_buys(db, kis, trading_mode="mock")

    assert voided == 0
    assert trade.status == "filled"
    db.commit.assert_not_called()


@pytest.mark.asyncio
async def test_void_skips_recent_buys_within_grace_window():
    """min_age_seconds 경과 전 매수는 정산 지연일 수 있으니 손대지 않음."""
    # cutoff에 못 미친 trade — DB select 자체가 빈 결과를 반환하는 시나리오
    db = _db_for_void([])  # cutoff 적용 결과로 빈 list가 들어왔다고 가정
    kis = _kis_with_balance([])

    voided = await void_unfilled_buys(db, kis, trading_mode="mock", min_age_seconds=300)

    assert voided == 0
    db.commit.assert_not_called()


@pytest.mark.asyncio
async def test_void_returns_zero_on_balance_fetch_failure():
    """KIS 잔고 조회 실패 시 안전하게 0 반환 (잘못된 강등 방지)."""
    db = _db_for_void([])
    kis = MagicMock()
    kis.get_balance = AsyncMock(side_effect=RuntimeError("network"))

    voided = await void_unfilled_buys(db, kis, trading_mode="mock")

    assert voided == 0
    db.commit.assert_not_called()
