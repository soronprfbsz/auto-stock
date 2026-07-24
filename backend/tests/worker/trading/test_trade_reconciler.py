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
    # read-only 사이클도 commit 호출 — idle 트랜잭션 누적 방지 (server_default=clock_timestamp 보호)
    db.commit.assert_called_once()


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


def _db_for_void(trades, *, sell_after_exists: bool = False):
    """void_unfilled_buys용 mock — Trade select + ScanDetail update 모두 처리.

    sell_after_exists=True면 "매수 이후 매도 trade 존재 여부" 조회에 1을 반환
    → 정상 매수→매도로 인식되어 강등 안 됨.
    """
    db = AsyncMock()
    # 첫 번째 select: 후보 매수 trade 리스트
    candidate_result = MagicMock()
    candidate_scalars = MagicMock()
    candidate_scalars.all = MagicMock(return_value=trades)
    candidate_result.scalars = MagicMock(return_value=candidate_scalars)

    # 두 번째 select: 매수 이후 매도 trade 존재 여부 (scalar_one_or_none)
    sell_after_result = MagicMock()
    sell_after_result.scalar_one_or_none = MagicMock(return_value=1 if sell_after_exists else None)

    update_result = MagicMock()
    update_result.rowcount = 0

    call_count = {"select": 0}

    async def _execute(stmt):
        from sqlalchemy.sql.dml import Update

        if isinstance(stmt, Update):
            return update_result
        # 첫 select는 후보 리스트, 그 다음 select(들)은 sell_after 조회
        call_count["select"] += 1
        if call_count["select"] == 1:
            return candidate_result
        return sell_after_result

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
    # read-only 사이클도 commit 호출 — idle 트랜잭션 누적 방지
    db.commit.assert_called_once()


@pytest.mark.asyncio
async def test_void_skips_recent_buys_within_grace_window():
    """min_age_seconds 경과 전 매수는 정산 지연일 수 있으니 손대지 않음."""
    # cutoff에 못 미친 trade — DB select 자체가 빈 결과를 반환하는 시나리오
    db = _db_for_void([])  # cutoff 적용 결과로 빈 list가 들어왔다고 가정
    kis = _kis_with_balance([])

    voided = await void_unfilled_buys(db, kis, trading_mode="mock", min_age_seconds=300)

    assert voided == 0
    # read-only 사이클도 commit 호출 — idle 트랜잭션 누적 방지
    db.commit.assert_called_once()


@pytest.mark.asyncio
async def test_void_returns_zero_on_balance_fetch_failure():
    """KIS 잔고 조회 실패 시 안전하게 0 반환 (잘못된 강등 방지)."""
    db = _db_for_void([])
    kis = MagicMock()
    kis.get_balance = AsyncMock(side_effect=RuntimeError("network"))

    voided = await void_unfilled_buys(db, kis, trading_mode="mock")

    assert voided == 0
    db.commit.assert_not_called()


@pytest.mark.asyncio
async def test_void_skips_when_sell_exists_after_buy():
    """매수 후 단타로 매도된 종목(잔고에서 빠짐)은 정상 매매로 인식해 강등 안 함."""
    old = datetime.now(timezone.utc) - timedelta(minutes=10)
    trade = _make_trade(
        "ORD400", side="buy", status="filled", price=44000, quantity=7, stock_code="098460", created_at=old
    )
    db = _db_for_void([trade], sell_after_exists=True)  # 매수 이후 매도 trade 있음
    kis = _kis_with_balance([])  # 매도되어 잔고에서 빠진 상태

    voided = await void_unfilled_buys(db, kis, trading_mode="mock")

    assert voided == 0
    assert trade.status == "filled"  # 강등 안 됨
    # read-only 사이클도 commit 호출 — idle 트랜잭션 누적 방지
    db.commit.assert_called_once()


# ─── escalate_unfilled_sells (ADR 0005) ──────────────────────────

from datetime import datetime as _dt  # noqa: E402

from app.worker.trading.jobs import trade_reconciler as _tr  # noqa: E402
from app.worker.trading.jobs.trade_reconciler import escalate_unfilled_sells  # noqa: E402

KST_TZ = timezone(timedelta(hours=9))
IN_WINDOW = _dt(2026, 7, 22, 10, 0, tzinfo=KST_TZ)  # 10:00 KST 연속거래
LATE_CONTINUOUS = _dt(2026, 7, 22, 15, 19, tzinfo=KST_TZ)  # 연속거래 막바지(구 15:18 창 밖·신 15:20 창 안)
AUCTION_START = _dt(2026, 7, 22, 15, 20, tzinfo=KST_TZ)  # 장마감 동시호가 시작(경계, 제외)
AFTER_WINDOW = _dt(2026, 7, 22, 15, 25, tzinfo=KST_TZ)  # 장마감 동시호가


def _make_sell(
    kis_order_no: str,
    *,
    order_type: str = "limit",
    age_sec: int = 120,
    quantity: int = 10,
):
    return SimpleNamespace(
        kis_order_no=kis_order_no,
        stock_code="005930",
        stock_name="삼성전자",
        strategy_type="pullback",
        side="sell",
        status="unconfirmed",
        order_type=order_type,
        price=70000,
        quantity=quantity,
        total_amount=70000 * quantity,
        created_at=datetime.now(timezone.utc) - timedelta(seconds=age_sec),
        trading_mode="real",
    )


def _kis_with_modify(is_success: bool = True, new_order_no: str = "NEW001"):
    kis = MagicMock()
    kis.modify_order = AsyncMock(
        return_value=SimpleNamespace(order_no=new_order_no, order_time="100000", is_success=is_success, message="")
    )
    return kis


@pytest.mark.asyncio
async def test_escalates_stale_limit_sell_to_market():
    """90초 넘은 미체결 지정가 매도는 시장가로 정정된다."""
    trade = _make_sell("ORD001", order_type="limit", age_sec=120)
    db = _db_with_trades([trade])
    kis = _kis_with_modify()

    n = await escalate_unfilled_sells(db, kis, "real", now_kst=IN_WINDOW)

    assert n == 1
    kis.modify_order.assert_awaited_once()
    _, kwargs = kis.modify_order.await_args
    assert kwargs["order_type"] == "01"
    assert kwargs["qty_all"] is True
    assert trade.order_type == "market"
    assert trade.kis_order_no == "NEW001"
    db.commit.assert_awaited()


@pytest.mark.asyncio
async def test_skips_outside_continuous_session():
    """장마감 동시호가 시간대에는 정정하지 않는다 (체결 대기가 정상)."""
    trade = _make_sell("ORD002", age_sec=120)
    db = _db_with_trades([trade])
    kis = _kis_with_modify()

    n = await escalate_unfilled_sells(db, kis, "real", now_kst=AFTER_WINDOW)

    assert n == 0
    kis.modify_order.assert_not_awaited()
    assert trade.order_type == "limit"


@pytest.mark.asyncio
async def test_escalates_late_continuous_session_edge():
    """연속거래 막바지(15:19)의 미체결 매도도 정정한다 — 창을 15:20으로 넓힌 엣지 보강."""
    trade = _make_sell("ORD003", order_type="limit", age_sec=120)
    db = _db_with_trades([trade])
    kis = _kis_with_modify()

    n = await escalate_unfilled_sells(db, kis, "real", now_kst=LATE_CONTINUOUS)

    assert n == 1
    kis.modify_order.assert_awaited_once()
    assert trade.order_type == "market"


@pytest.mark.asyncio
async def test_skips_at_auction_start_boundary():
    """15:20 정각(장마감 동시호가 시작)은 창 밖 — 정정하지 않는다."""
    trade = _make_sell("ORD004", age_sec=120)
    db = _db_with_trades([trade])
    kis = _kis_with_modify()

    n = await escalate_unfilled_sells(db, kis, "real", now_kst=AUCTION_START)

    assert n == 0
    kis.modify_order.assert_not_awaited()
    assert trade.order_type == "limit"


@pytest.mark.asyncio
async def test_skips_mock_mode():
    db = _db_with_trades([_make_sell("ORD003")])
    kis = _kis_with_modify()

    n = await escalate_unfilled_sells(db, kis, "mock", now_kst=IN_WINDOW)

    assert n == 0
    kis.modify_order.assert_not_awaited()


@pytest.mark.asyncio
async def test_modify_failure_keeps_trade_untouched():
    """정정 거부(이미 체결/만료 등) 시 상태를 바꾸지 않는다."""
    trade = _make_sell("ORD004", age_sec=120)
    db = _db_with_trades([trade])
    kis = _kis_with_modify(is_success=False)

    n = await escalate_unfilled_sells(db, kis, "real", now_kst=IN_WINDOW)

    assert n == 0
    assert trade.order_type == "limit"
    assert trade.kis_order_no == "ORD004"


@pytest.mark.asyncio
async def test_locked_market_sell_alerts_once(monkeypatch):
    """시장가인데도 장기 미체결(하한가 잠김 의심)은 정정 없이 1회만 알림."""
    _tr._locked_sell_alerted.clear()
    sent = []

    async def _fake_send(msg):
        sent.append(msg)

    monkeypatch.setattr("app.common.notification.telegram.send_telegram", _fake_send)
    trade = _make_sell("ORD005", order_type="market", age_sec=400)
    db = _db_with_trades([trade])
    kis = _kis_with_modify()

    n1 = await escalate_unfilled_sells(db, kis, "real", now_kst=IN_WINDOW)
    n2 = await escalate_unfilled_sells(db, kis, "real", now_kst=IN_WINDOW)

    assert n1 == 0 and n2 == 0
    kis.modify_order.assert_not_awaited()
    assert len(sent) == 1  # dedup — 주문번호당 1회
    assert "005930" in sent[0]


@pytest.mark.asyncio
async def test_young_market_sell_not_alerted():
    """시장가 미체결이라도 알림 임계(300초) 전에는 조용히 대기한다."""
    _tr._locked_sell_alerted.clear()
    trade = _make_sell("ORD006", order_type="market", age_sec=120)
    db = _db_with_trades([trade])
    kis = _kis_with_modify()

    n = await escalate_unfilled_sells(db, kis, "real", now_kst=IN_WINDOW)

    assert n == 0
    assert "ORD006" not in _tr._locked_sell_alerted
