"""KIS 체결내역과 DB trade 테이블 정합성 검증"""

from datetime import datetime, timezone

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.market.timezone import KST
from app.common.notification.telegram import send_telegram
from app.domains.trade.models import Trade
from app.external.kis.domestic_stock import KisDomesticStock

logger = structlog.get_logger()


async def verify_today_trades(db: AsyncSession, kis_stock: KisDomesticStock, trading_mode: str = "mock") -> None:
    """당일 KIS 체결내역과 DB trade 테이블을 비교하여 불일치 경고"""
    # KIS 당일 체결내역 조회
    kis_executions = await kis_stock.get_executions()
    if not kis_executions:
        logger.info("체결내역 검증: KIS 당일 체결 없음")
        return

    # DB 당일 체결 거래 조회
    today_kst = datetime.now(KST).replace(hour=0, minute=0, second=0, microsecond=0)
    today_utc = today_kst.astimezone(timezone.utc)

    db_result = await db.execute(
        select(Trade).where(
            Trade.created_at >= today_utc,
            Trade.status.in_(["filled", "simulated", "unconfirmed"]),
            Trade.trading_mode == trading_mode,
        )
    )
    db_trades = list(db_result.scalars().all())

    # KIS 주문번호 기준으로 비교
    kis_order_nos = {e.order_no for e in kis_executions if e.order_no}
    db_order_nos = {t.kis_order_no for t in db_trades if t.kis_order_no and t.kis_order_no != "DRY_RUN"}

    # KIS에만 있는 체결 (DB에 기록 안 된 거래)
    kis_only = kis_order_nos - db_order_nos
    # DB에만 있는 체결 (KIS에서 확인 안 되는 거래)
    db_only = db_order_nos - kis_order_nos

    if not kis_only and not db_only:
        logger.info("체결내역 검증 통과", kis_count=len(kis_executions), db_count=len(db_trades))
        return

    # 불일치 상세 정보
    warnings = []
    if kis_only:
        for e in kis_executions:
            if e.order_no in kis_only:
                warnings.append(
                    f"  KIS에만 존재: {e.stock_name}({e.stock_code}) {e.side} {e.quantity}주 @{e.price:,}원 주문번호={e.order_no}"
                )
    if db_only:
        for t in db_trades:
            if t.kis_order_no in db_only:
                warnings.append(
                    f"  DB에만 존재: {t.stock_name}({t.stock_code}) "
                    f"[{t.strategy_type}] {t.side} {t.quantity}주 @{t.price:,}원 "
                    f"주문번호={t.kis_order_no}"
                )

    warning_text = "\n".join(warnings)
    logger.warning(
        "체결내역 불일치 감지",
        kis_only=len(kis_only),
        db_only=len(db_only),
        details=warning_text,
    )

    await send_telegram(
        f"⚠️ [체결내역 불일치]\nKIS에만 {len(kis_only)}건 / DB에만 {len(db_only)}건\n{warning_text[:500]}"
    )
