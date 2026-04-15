"""scan_detail의 price_after_5m/10m을 price_history에서 백필하는 배치

주기적으로 실행되어, price_at_event는 있지만 price_after_5m/10m이
아직 채워지지 않은 레코드를 찾아서 price_history에서 가격을 조회하여 업데이트한다.
"""

from datetime import timedelta

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.scan_detail.models import ScanDetail
from app.domains.stock.models import PriceHistory

logger = structlog.get_logger()


async def backfill_prices(db: AsyncSession, batch_size: int = 100) -> int:
    """price_after_5m/10m이 비어있는 scan_detail 레코드를 백필한다.

    조건: price_at_event가 있고, created_at이 10분 이상 지난 레코드.
    Returns: 업데이트한 건수.
    """
    from datetime import datetime, timezone

    cutoff = datetime.now(timezone.utc) - timedelta(minutes=12)

    # 백필 대상: price_at_event 있고, 5분 후 가격이 없고, 12분 이상 경과
    targets = (
        (
            await db.execute(
                select(ScanDetail)
                .where(
                    ScanDetail.price_at_event.isnot(None),
                    ScanDetail.price_after_5m.is_(None),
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

        # 5분 후 가격
        p5 = await _find_nearest_price(db, sd.stock_code, t + timedelta(minutes=5))
        # 10분 후 가격
        p10 = await _find_nearest_price(db, sd.stock_code, t + timedelta(minutes=10))

        if p5 or p10:
            if p5:
                sd.price_after_5m = p5
            if p10:
                sd.price_after_10m = p10
            updated += 1

    if updated:
        await db.commit()
        logger.info("scan_detail 가격 백필 완료", updated=updated, total=len(targets))

    return updated


async def _find_nearest_price(
    db: AsyncSession,
    stock_code: str,
    target_time,
) -> int | None:
    """target_time 근처(±60초)에서 가장 가까운 price_history 가격을 찾는다."""
    from sqlalchemy import func

    result = (
        await db.execute(
            select(PriceHistory.price)
            .where(
                PriceHistory.stock_code == stock_code,
                PriceHistory.recorded_at.between(
                    target_time - timedelta(seconds=60),
                    target_time + timedelta(seconds=60),
                ),
            )
            .order_by(func.abs(func.extract("epoch", PriceHistory.recorded_at - target_time)))
            .limit(1)
        )
    ).scalar_one_or_none()

    return int(result) if result else None
