"""체결가 보정 — KIS 당일 체결 내역으로 DB Trade 가격/수량 보정 + 미체결 매수 강등"""

from datetime import datetime, timedelta, timezone

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.market.timezone import KST
from app.common.stock.code import normalize_stock_code
from app.domains.scan_detail.models import ScanDetail
from app.domains.trade.models import Trade
from app.external.kis.domestic_stock import KisDomesticStock
from app.worker.trading.core.defaults import (
    SELL_ESCALATION_AFTER_SEC,
    SELL_ESCALATION_WINDOW_END,
    SELL_LOCKED_ALERT_AFTER_SEC,
)

logger = structlog.get_logger()

# 매수 후 KIS 잔고에 반영될 때까지의 정산 지연을 허용하는 기본 윈도우.
# 모의는 mock 정산 사이클이 수 분에 한 번 돌아 5분으로는 부족 — 정상 매수가
# 일시적으로 잔고 미반영으로 강등되고 holding_sync 가 unknown 으로 재INSERT 되는
# 사이클을 만들었다. 15분으로 늘려 정상 매수의 잘못된 강등을 줄인다.
DEFAULT_VOID_MIN_AGE_SEC = 900


async def reconcile_today_trades(
    db: AsyncSession,
    kis_stock: KisDomesticStock,
    trading_mode: str,
) -> int:
    """당일 filled Trade 중 KIS 체결가와 다른 건을 보정. 보정 건수 반환."""

    # 1. KIS 당일 체결 내역 조회
    try:
        executions = await kis_stock.get_executions()
    except Exception as e:
        logger.warning("체결 내역 조회 실패", strategy="reconciler", error=f"{type(e).__name__}: {e}")
        return 0

    if not executions:
        return 0

    # 2. order_no → (price, quantity, total_amount) 매핑
    #    같은 order_no의 부분체결은 가중평균: sum(total_amount) / sum(quantity)
    kis_map: dict[str, tuple[int, int, int]] = {}
    for e in executions:
        if not e.order_no or e.quantity <= 0:
            continue
        if e.order_no in kis_map:
            prev_price, prev_qty, prev_amt = kis_map[e.order_no]
            kis_map[e.order_no] = (0, prev_qty + e.quantity, prev_amt + e.total_amount)
        else:
            kis_map[e.order_no] = (e.price, e.quantity, e.total_amount)

    # 가중평균가 재계산
    for order_no, (_, qty, amt) in kis_map.items():
        avg_price = int(amt / qty) if qty > 0 and amt > 0 else 0
        kis_map[order_no] = (avg_price, qty, amt)

    # 3. 당일 filled Trade with kis_order_no 조회
    today_start = datetime.now(KST).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)

    result = await db.execute(
        select(Trade).where(
            Trade.status.in_(["filled", "simulated", "unconfirmed"]),
            Trade.kis_order_no.isnot(None),
            Trade.created_at >= today_start,
            Trade.trading_mode == trading_mode,
        )
    )
    trades = result.scalars().all()

    # 4. 매칭 + 보정 + unconfirmed 승격
    updated = 0
    promoted = 0
    for trade in trades:
        kis_data = kis_map.get(trade.kis_order_no)
        if not kis_data:
            continue

        kis_price, kis_qty, kis_amt = kis_data
        if kis_price <= 0:
            continue

        needs_update = False
        old_price = trade.price
        old_qty = trade.quantity
        old_status = trade.status

        if trade.price != kis_price:
            trade.price = kis_price
            needs_update = True
        if trade.quantity != kis_qty and kis_qty > 0:
            trade.quantity = kis_qty
            needs_update = True

        # unconfirmed → filled 승격
        # KIS 체결내역에 매칭되는 주문이 실제 체결량과 함께 존재하면 체결 확정.
        # 특히 SELL_SUCCESS_STATUSES에 unconfirmed가 빠져 있어 매도 차감이 안 되는 문제 방지.
        if trade.status == "unconfirmed" and kis_qty > 0:
            trade.status = "filled"
            needs_update = True
            promoted += 1
            logger.info(
                "unconfirmed → filled 승격",
                strategy="reconciler",
                stock_code=trade.stock_code,
                side=trade.side,
                kis_order_no=trade.kis_order_no,
                qty=kis_qty,
                price=kis_price,
            )

        if needs_update:
            trade.total_amount = trade.price * trade.quantity
            updated += 1
            if old_status == trade.status:  # 승격 로그는 위에서 별도 출력
                logger.info(
                    "체결가 보정",
                    strategy="reconciler",
                    stock_code=trade.stock_code,
                    old_price=old_price,
                    new_price=trade.price,
                    old_qty=old_qty,
                    new_qty=trade.quantity,
                    kis_order_no=trade.kis_order_no,
                )

    # read-only 사이클에서도 commit 으로 트랜잭션 종료 — 60초 주기 SELECT 가 idle 트랜잭션을
    # 누적시키면 그 BEGIN 시각이 후속 INSERT/UPDATE 의 server_default/onupdate 에 박힌다.
    await db.commit()
    if updated and promoted:
        logger.info("체결 보정 사이클 완료", strategy="reconciler", updated=updated, promoted=promoted)

    return updated


async def void_unfilled_buys(
    db: AsyncSession,
    kis_stock: KisDomesticStock,
    trading_mode: str,
    *,
    min_age_seconds: int = DEFAULT_VOID_MIN_AGE_SEC,
) -> int:
    """KIS 잔고에 반영되지 않은 매수 Trade를 'rejected'로 강등.

    당일 매수 trade 중:
      - status ∈ {filled, simulated, unconfirmed}
      - created_at이 min_age_seconds 이상 경과
      - KIS 잔고에 stock_code 자체가 존재하지 않음
      - 같은 종목·전략의 매수 이후 매도 trade가 존재하지 않음
    인 건을 'rejected'로 강등하고, 같은 종목·전략의 당일 scan_detail.phase='entry'를
    'entry_rejected'로 강등한다.

    네 번째 조건이 핵심 가드: 매수 후 단타로 손절/익절된 종목은 KIS 잔고에서도
    사라지지만 매수는 정상이었으므로 강등하면 안 된다. 부분 체결/복수 전략 보유는
    잔고에 일부라도 존재하므로 첫 번째 잔고 조건에서 보호됨 (holding_sync가
    수량 매칭 담당). 모의는 KIS 체결내역 매칭이 불가능해 본 함수가 유일한 보정 경로.

    Returns: 강등된 trade 건수.
    """

    try:
        balance = await kis_stock.get_balance()
    except Exception as e:
        logger.warning("KIS 잔고 조회 실패 (void)", strategy="reconciler", error=f"{type(e).__name__}: {e}")
        return 0

    kis_codes = {normalize_stock_code(item.stock_code) for item in balance.items}

    now_utc = datetime.now(timezone.utc)
    cutoff = now_utc - timedelta(seconds=min_age_seconds)
    today_start = datetime.now(KST).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)

    trades = (
        (
            await db.execute(
                select(Trade).where(
                    Trade.side == "buy",
                    Trade.status.in_(["filled", "simulated", "unconfirmed"]),
                    Trade.created_at >= today_start,
                    Trade.created_at < cutoff,
                    Trade.trading_mode == trading_mode,
                )
            )
        )
        .scalars()
        .all()
    )

    voided = 0
    for trade in trades:
        normalized = normalize_stock_code(trade.stock_code)
        if normalized in kis_codes:
            continue  # KIS 잔고에 존재 → holding_sync가 수량 매칭 담당, 손대지 않음

        # 매수 이후 같은 종목·전략의 매도 trade가 있으면 정상 매수→매도 (단타 손절/익절 등).
        # KIS 잔고에서 빠진 이유가 매도 때문이므로 강등하면 안 된다.
        sell_after = (
            await db.execute(
                select(Trade.id)
                .where(
                    Trade.side == "sell",
                    Trade.stock_code.in_({normalized, trade.stock_code}),
                    Trade.strategy_type == trade.strategy_type,
                    Trade.status.in_(["filled", "simulated", "unconfirmed"]),
                    Trade.trading_mode == trading_mode,
                    Trade.created_at > trade.created_at,
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if sell_after is not None:
            continue

        old_status = trade.status
        age_min = int((now_utc - trade.created_at).total_seconds() // 60)
        reason = f"KIS 잔고 미반영 ({age_min}분 경과)"
        trade.status = "rejected"
        trade.error_message = (
            f"{trade.error_message} | reconciler: {reason}" if trade.error_message else f"reconciler: {reason}"
        )

        # 같은 종목·전략의 당일 scan_detail.phase='entry'를 'entry_rejected'로 강등
        await db.execute(
            update(ScanDetail)
            .where(
                ScanDetail.stock_code.in_({normalized, trade.stock_code}),
                ScanDetail.strategy_type == trade.strategy_type,
                ScanDetail.phase == "entry",
                ScanDetail.trading_mode == trading_mode,
                ScanDetail.created_at >= today_start,
            )
            .values(phase="entry_rejected", block_reason=f"reconciler: {reason}")
        )

        voided += 1
        logger.warning(
            "매수 Trade 강등 (KIS 잔고 미반영)",
            strategy="reconciler",
            stock_code=trade.stock_code,
            strategy_type=trade.strategy_type,
            old_status=old_status,
            kis_order_no=trade.kis_order_no,
            age_min=age_min,
        )

    # read-only 사이클도 commit — idle 트랜잭션 누적 방지 (위 reconcile_today_trades 주석 참고)
    await db.commit()

    return voided


async def promote_back_voided_buys(
    db: AsyncSession,
    kis_stock: KisDomesticStock,
    trading_mode: str,
) -> int:
    """이전에 'rejected'로 강등된 today's 매수 trade 중 KIS 잔고에 정상 반영된 건을
    'filled'로 복원한다.

    void_unfilled_buys 가 KIS 잔고 반영 지연으로 정상 매수를 잘못 강등했을 때
    이후 사이클에서 자동 복원하기 위한 보정 경로. 같은 종목·전략의 매도 trade가
    그 사이에 들어오지 않았고, KIS 잔고에 종목이 존재하면 복원 대상이다.

    같은 종목·전략의 scan_detail.phase='entry_rejected' (block_reason 에 'reconciler'
    포함) 도 함께 'entry'로 되돌린다.

    Returns: 복원된 trade 건수.
    """

    try:
        balance = await kis_stock.get_balance()
    except Exception as e:
        logger.warning("KIS 잔고 조회 실패 (promote_back)", strategy="reconciler", error=f"{type(e).__name__}: {e}")
        return 0

    kis_codes = {normalize_stock_code(item.stock_code) for item in balance.items}
    if not kis_codes:
        return 0

    today_start = datetime.now(KST).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)

    rejected_trades = (
        (
            await db.execute(
                select(Trade).where(
                    Trade.side == "buy",
                    Trade.status == "rejected",
                    Trade.created_at >= today_start,
                    Trade.trading_mode == trading_mode,
                )
            )
        )
        .scalars()
        .all()
    )

    promoted = 0
    for trade in rejected_trades:
        normalized = normalize_stock_code(trade.stock_code)
        if normalized not in kis_codes:
            continue
        # reconciler 가 강등한 흔적이 있는 trade 만 복원 (사용자/엔진의 명시적 거부는 유지)
        err = (trade.error_message or "").lower()
        if "reconciler" not in err:
            continue

        # 같은 종목·전략의 매도가 사이에 들어왔으면 복원 의미 없음
        sell_after = (
            await db.execute(
                select(Trade.id)
                .where(
                    Trade.side == "sell",
                    Trade.stock_code.in_({normalized, trade.stock_code}),
                    Trade.strategy_type == trade.strategy_type,
                    Trade.status.in_(["filled", "simulated", "unconfirmed"]),
                    Trade.trading_mode == trading_mode,
                    Trade.created_at > trade.created_at,
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if sell_after is not None:
            continue

        trade.status = "filled"
        trade.error_message = (
            f"{trade.error_message} | reconciler: KIS 잔고 반영 확인 — 복원" if trade.error_message else None
        )

        await db.execute(
            update(ScanDetail)
            .where(
                ScanDetail.stock_code.in_({normalized, trade.stock_code}),
                ScanDetail.strategy_type == trade.strategy_type,
                ScanDetail.phase == "entry_rejected",
                ScanDetail.trading_mode == trading_mode,
                ScanDetail.created_at >= today_start,
                ScanDetail.block_reason.like("%reconciler%"),
            )
            .values(phase="entry", block_reason=None)
        )

        promoted += 1
        logger.info(
            "매수 Trade 복원 (KIS 잔고 반영 확인)",
            strategy="reconciler",
            stock_code=trade.stock_code,
            strategy_type=trade.strategy_type,
            kis_order_no=trade.kis_order_no,
        )

    # read-only 사이클도 commit — idle 트랜잭션 누적 방지 (위 reconcile_today_trades 주석 참고)
    await db.commit()

    return promoted


# ─── 매도 에스컬레이션 워치독 (ADR 0005) ──────────────────────────

# 시장가 미체결(하한가 잠김 의심) 알림 dedup — 프로세스 수명 동안 주문번호당 1회.
_locked_sell_alerted: set[str] = set()


async def escalate_unfilled_sells(
    db: AsyncSession,
    kis_stock: KisDomesticStock,
    trading_mode: str,
    *,
    after_seconds: int = SELL_ESCALATION_AFTER_SEC,
    now_kst: datetime | None = None,
) -> int:
    """미체결 매도 주문을 시장가로 정정하는 전략 공통 보험 계층 (ADR 0005).

    당일 unconfirmed 매도 중 after_seconds 이상 미체결 건을 KIS 정정
    (order-rvsecncl, ORD_DVSN=01·잔량 전부)으로 시장가 전환한다. 각 전략의 지정가
    1차 시도는 유지된다 — 이 워치독은 급락으로 지정가가 안 잡힐 때만 개입한다.

    - 연속거래 시간(09:00~15:18 KST)에만 동작: 장전/장마감 동시호가 접수 주문은
      체결 대기가 정상이므로 제외.
    - 이미 시장가인 미체결(=정정 완료 포함)은 정정 수단이 없다 — 하한가 잠김·거래정지
      의심이므로 SELL_LOCKED_ALERT_AFTER_SEC 경과 시 텔레그램 1회 알림만 남긴다
      (주문은 유효 유지 — 잠김 해제 시 자동 체결).
    - real 전용: mock 매도는 simulated 로 즉시 확정되어 대상이 없다.

    Returns: 시장가 정정 접수 건수.
    """
    if trading_mode != "real":
        return 0
    now = now_kst or datetime.now(KST)
    minutes = now.hour * 60 + now.minute
    window_end = SELL_ESCALATION_WINDOW_END[0] * 60 + SELL_ESCALATION_WINDOW_END[1]
    if not (9 * 60 <= minutes < window_end):
        return 0

    now_utc = datetime.now(timezone.utc)
    cutoff = now_utc - timedelta(seconds=after_seconds)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)

    trades = (
        (
            await db.execute(
                select(Trade).where(
                    Trade.side == "sell",
                    Trade.status == "unconfirmed",
                    Trade.kis_order_no.isnot(None),
                    Trade.trading_mode == trading_mode,
                    Trade.created_at >= today_start,
                    Trade.created_at < cutoff,
                )
            )
        )
        .scalars()
        .all()
    )
    if not trades:
        return 0

    escalated = 0
    for trade in trades:
        age_sec = int((now_utc - trade.created_at).total_seconds())

        if trade.order_type == "market":
            if age_sec >= SELL_LOCKED_ALERT_AFTER_SEC and trade.kis_order_no not in _locked_sell_alerted:
                _locked_sell_alerted.add(trade.kis_order_no)
                logger.warning(
                    "시장가 매도 장기 미체결 — 하한가 잠김/거래정지 의심",
                    strategy="reconciler",
                    stock_code=trade.stock_code,
                    strategy_type=trade.strategy_type,
                    kis_order_no=trade.kis_order_no,
                    age_sec=age_sec,
                )
                try:
                    from app.common.notification.telegram import send_telegram

                    await send_telegram(
                        f"⚠️ 시장가 매도 {age_sec // 60}분 미체결: {trade.stock_name}"
                        f"({trade.stock_code}) {trade.quantity}주 — 하한가 잠김/거래정지 의심. "
                        f"주문은 유효(해제 시 자동 체결)."
                    )
                except Exception:
                    pass
            continue

        try:
            res = await kis_stock.modify_order(
                trade.kis_order_no,
                trade.stock_code,
                trade.quantity,
                0,
                qty_all=True,
                order_type="01",  # 시장가
            )
        except Exception as e:
            logger.warning(
                "매도 시장가 정정 실패",
                strategy="reconciler",
                stock_code=trade.stock_code,
                kis_order_no=trade.kis_order_no,
                error=f"{type(e).__name__}: {e}",
            )
            continue

        if res.is_success:
            old_no = trade.kis_order_no
            if res.order_no:
                trade.kis_order_no = res.order_no
            trade.order_type = "market"
            escalated += 1
            logger.info(
                "매도 에스컬레이션: 지정가 → 시장가 정정",
                strategy="reconciler",
                stock_code=trade.stock_code,
                strategy_type=trade.strategy_type,
                old_order_no=old_no,
                new_order_no=res.order_no,
                age_sec=age_sec,
                limit_price=trade.price,
            )
        else:
            # 이미 전량 체결·취소·만료된 주문 등 — 체결이면 reconcile 이 다음 사이클에 승격
            logger.info(
                "매도 정정 거부 (체결/만료 추정)",
                strategy="reconciler",
                stock_code=trade.stock_code,
                kis_order_no=trade.kis_order_no,
                message=res.message,
            )

    if escalated:
        await db.commit()
    return escalated
