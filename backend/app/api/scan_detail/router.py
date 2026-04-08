"""스크리닝 상세 API"""

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.scan_detail.model import ScanDetail
from app.api.scan_detail.schema import ScanDetailResponse
from app.common.dependency import get_db, get_redis
from app.common.schema import ListResponse
from app.external.kis.auth import get_trading_mode

router = APIRouter()


@router.get("", response_model=ListResponse[ScanDetailResponse])
async def get_scan_details(
    scan_log_id: str = Query(..., alias="scanLogId"),
    phase: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
):
    """특정 스캔의 종목별 상세 조회"""
    mode = await get_trading_mode(redis)
    query = select(ScanDetail).where(
        ScanDetail.scan_log_id == scan_log_id,
        ScanDetail.trading_mode == mode,
    )

    if phase:
        query = query.where(ScanDetail.phase == phase)

    query = query.order_by(ScanDetail.created_at.asc())
    results = (await db.execute(query)).scalars().all()

    items = [
        ScanDetailResponse(
            id=r.id,
            scan_log_id=r.scan_log_id,
            stock_code=r.stock_code,
            stock_name=r.stock_name,
            phase=r.phase,
            signals=r.signals,
            block_reason=r.block_reason,
            score=r.score,
            detail=r.detail,
            ai_decision_id=r.ai_decision_id,
            price_at_event=r.price_at_event,
            price_after_5m=r.price_after_5m,
            price_after_10m=r.price_after_10m,
            context=r.context,
            strategy_type=r.strategy_type,
            created_at=r.created_at,
        )
        for r in results
    ]

    return ListResponse(items=items)
