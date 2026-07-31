"""scan_detail의 price_after_1m/2m/3m/5m/10m을 price_history에서 백필하는 배치

주기적으로 실행되어, price_at_event는 있지만 price_after_*m 가
아직 채워지지 않은 레코드를 찾아서 price_history에서 가격을 조회하여 업데이트한다.

1/2/3분: 스캘핑 holding period(180~240초) 분석용 — 5분 컬럼은 timeout 이후라 부정확.
5/10분: 데이트레이딩/단기 분석용.
"""

from datetime import timedelta

import structlog
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.scan_detail.models import ScanDetail
from app.domains.scan_detail.repositories import INSTRUMENTATION_PHASES
from app.domains.stock.models import PriceHistory

logger = structlog.get_logger()


async def backfill_prices(db: AsyncSession, batch_size: int = 100) -> int:
    """price_after_*m 중 하나라도 비어있는 scan_detail 레코드를 백필한다.

    조건: price_at_event가 있고, created_at이 12분 이상 지난 레코드.
    1/2/3/5/10분 컬럼 중 비어 있는 모든 항목을 한 번에 채운다.
    Returns: 업데이트한 건수.
    """
    from datetime import datetime, timezone

    cutoff = datetime.now(timezone.utc) - timedelta(minutes=12)

    # 백필 대상: price_at_event 있고, *m 중 하나라도 비어 있고, 12분 이상 경과
    targets = (
        (
            await db.execute(
                select(ScanDetail)
                .where(
                    ScanDetail.price_at_event.isnot(None),
                    # 계측 전용 phase 제외. 유니버스 스냅샷은 게이트 탈락 종목이 대부분이라
                    # 콜렉터에 구독되지 않아 price_history 에 행 자체가 없다 → 5회 조회가
                    # 전부 헛돌면서 배치 슬롯만 먹는다. price_history 는 (stock_code,
                    # recorded_at) 인덱스가 없어 조회 1회가 21M행 seq scan 이다.
                    # 스냅샷의 forward 는 universe_labeler 가 KIS 분봉으로 더 정확히 붙인다.
                    ScanDetail.phase.notin_(INSTRUMENTATION_PHASES),
                    or_(
                        ScanDetail.price_after_1m.is_(None),
                        ScanDetail.price_after_2m.is_(None),
                        ScanDetail.price_after_3m.is_(None),
                        ScanDetail.price_after_5m.is_(None),
                        ScanDetail.price_after_10m.is_(None),
                    ),
                    ScanDetail.created_at <= cutoff,
                )
                .order_by(ScanDetail.created_at.desc())
                .limit(batch_size)
            )
        )
        .scalars()
        .all()
    )

    if not targets:
        return 0

    updated = 0
    for sd in targets:
        t = sd.created_at
        # tolerance: 짧은 offset 일수록 좁게 매칭 (분 단위 분석 정확도 보존)
        offsets = (
            ("price_after_1m", 1, 15),
            ("price_after_2m", 2, 15),
            ("price_after_3m", 3, 15),
            ("price_after_5m", 5, 30),
            ("price_after_10m", 10, 60),
        )
        any_set = False
        for attr, minutes, tol_sec in offsets:
            if getattr(sd, attr) is not None:
                continue
            p = await _find_nearest_price(db, sd.stock_code, t + timedelta(minutes=minutes), tolerance_sec=tol_sec)
            if p:
                setattr(sd, attr, p)
                any_set = True
        if any_set:
            updated += 1

    if updated:
        await db.commit()
        logger.info("scan_detail 가격 백필 완료", updated=updated, total=len(targets))

    return updated


async def _find_nearest_price(
    db: AsyncSession,
    stock_code: str,
    target_time,
    tolerance_sec: int = 60,
) -> int | None:
    """target_time 근처(±tolerance_sec)에서 가장 가까운 price_history 가격을 찾는다."""
    from sqlalchemy import func

    result = (
        await db.execute(
            select(PriceHistory.price)
            .where(
                PriceHistory.stock_code == stock_code,
                PriceHistory.recorded_at.between(
                    target_time - timedelta(seconds=tolerance_sec),
                    target_time + timedelta(seconds=tolerance_sec),
                ),
            )
            .order_by(func.abs(func.extract("epoch", PriceHistory.recorded_at - target_time)))
            .limit(1)
        )
    ).scalar_one_or_none()

    return int(result) if result else None
