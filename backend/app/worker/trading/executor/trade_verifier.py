"""KIS 체결내역과 DB trade 테이블 정합성 검증"""

import hashlib
from datetime import datetime, timezone
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.market.timezone import KST
from app.common.notification.telegram import send_telegram
from app.domains.trade.models import Trade
from app.external.kis.domestic_stock import KisDomesticStock

logger = structlog.get_logger()

# 같은 불일치 hash에 대해 25시간 동안 텔레그램 1회로 제한 (TTL 만료 후엔 다시 알림).
_ALERT_HASH_KEY = "verify:last_alert_hash"
_ALERT_HASH_TTL_SEC = 25 * 3600


def _compute_alert_hash(kis_only: set[str], db_only: set[str]) -> str:
    """KIS-only / DB-only 주문번호 집합의 stable hash."""
    payload = "|".join(sorted(kis_only)) + "::" + "|".join(sorted(db_only))
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()


async def verify_today_trades(
    db: AsyncSession,
    kis_stock: KisDomesticStock,
    trading_mode: str = "mock",
    redis_client: Any = None,
) -> None:
    """당일 KIS 체결내역과 DB trade 테이블을 비교하여 불일치 경고.

    ``redis_client`` 주입 시 동일 불일치(같은 KIS-only/DB-only 주문번호 집합)에
    대해서는 텔레그램 알림을 25시간 1회로 제한한다(교차-사이클 dedup). 로그는
    매 호출 남는다. Redis 장애 시엔 안전상 알림을 막지 않는다.
    """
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
    # db_only(KIS에 없는 DB 거래) 판정에서 unconfirmed 는 제외한다. 동시호가 주문
    # (15:20~15:30 접수 → 15:30 단일가 체결)·체결확인 폴링 타임아웃으로 아직 KIS
    # 체결내역에 없는 게 정상이며, reconciler 가 filled 승격/rejected 강등으로 처리한다.
    # 확정된 filled/simulated 가 KIS 에 없을 때만 진짜 불일치다(유령 체결).
    # (kis_only 방향은 unconfirmed 도 db_order_nos 에 포함해 매칭 누락 오탐을 막는다.)
    db_confirmed_order_nos = {
        t.kis_order_no
        for t in db_trades
        if t.kis_order_no and t.kis_order_no != "DRY_RUN" and t.status in ("filled", "simulated")
    }

    # KIS에만 있는 체결 (DB에 기록 안 된 거래)
    kis_only = kis_order_nos - db_order_nos
    # DB에만 있는 체결 (KIS에서 확인 안 되는 확정 거래 — unconfirmed 제외)
    db_only = db_confirmed_order_nos - kis_order_nos

    if not kis_only and not db_only:
        logger.info("체결내역 검증 통과", kis_count=len(kis_executions), db_count=len(db_trades))
        # 통과 시 stale dedup key 정리 — 다음 신규 불일치 발생 시 첫 알림 보장
        if redis_client is not None:
            try:
                await redis_client.delete(_ALERT_HASH_KEY)
            except Exception:
                pass
        return

    # 불일치 상세 정보
    warnings = []
    if kis_only:
        for e in kis_executions:
            if e.order_no in kis_only:
                warnings.append(
                    f"  KIS에만 존재: {e.stock_name}({e.stock_code}) "
                    f"{e.side} {e.quantity}주 @{e.price:,}원 주문번호={e.order_no}"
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

    # 교차-사이클 dedup — 같은 불일치 hash가 25h TTL 안에 알려졌으면 텔레그램 스킵
    should_notify = True
    if redis_client is not None:
        try:
            new_hash = _compute_alert_hash(kis_only, db_only)
            last_hash = await redis_client.get(_ALERT_HASH_KEY)
            if isinstance(last_hash, bytes):
                last_hash = last_hash.decode()
            if last_hash == new_hash:
                should_notify = False
                logger.info("체결내역 불일치 — 동일 상태 알림 억제(dedup)", hash=new_hash[:12])
            else:
                await redis_client.set(_ALERT_HASH_KEY, new_hash, ex=_ALERT_HASH_TTL_SEC)
        except Exception as e:
            logger.warning("verify dedup Redis 실패 — 알림 계속 전송", error=str(e))

    if should_notify:
        await send_telegram(
            f"⚠️ [체결내역 불일치]\nKIS에만 {len(kis_only)}건 / DB에만 {len(db_only)}건\n{warning_text[:500]}"
        )
