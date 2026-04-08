"""스크리닝 상세 API"""

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.scan_detail.model import ScanDetail
from app.api.scan_detail.schema import ScanDetailResponse
from app.api.scan_log.model import ScanLog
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
    query = (
        select(ScanDetail, ScanLog.strategy_type.label("log_strategy_type"))
        .join(ScanLog, ScanDetail.scan_log_id == ScanLog.id, isouter=True)
        .where(
            ScanDetail.scan_log_id == scan_log_id,
            ScanDetail.trading_mode == mode,
        )
    )

    if phase:
        query = query.where(ScanDetail.phase == phase)

    query = query.order_by(ScanDetail.created_at.asc())
    results = (await db.execute(query)).all()

    items = [
        ScanDetailResponse(
            id=r.ScanDetail.id,
            scan_log_id=r.ScanDetail.scan_log_id,
            stock_code=r.ScanDetail.stock_code,
            stock_name=r.ScanDetail.stock_name,
            phase=r.ScanDetail.phase,
            signals=r.ScanDetail.signals,
            block_reason=r.ScanDetail.block_reason,
            score=r.ScanDetail.score,
            detail=r.ScanDetail.detail,
            ai_decision_id=r.ScanDetail.ai_decision_id,
            price_at_event=r.ScanDetail.price_at_event,
            price_after_5m=r.ScanDetail.price_after_5m,
            price_after_10m=r.ScanDetail.price_after_10m,
            context=r.ScanDetail.context,
            strategy_type=r.ScanDetail.strategy_type or r.log_strategy_type,
            created_at=r.ScanDetail.created_at,
        )
        for r in results
    ]

    return ListResponse(items=items)


@router.get("/by-stock", response_model=ListResponse[ScanDetailResponse])
async def get_scan_details_by_stock(
    stock_code: str = Query(..., alias="stockCode"),
    phase: str | None = Query(None),
    limit: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
):
    """종목별 AI 판단 이력 조회 (ai_pass, ai_block 등)"""
    mode = await get_trading_mode(redis)
    query = (
        select(ScanDetail, ScanLog.strategy_type.label("log_strategy_type"))
        .join(ScanLog, ScanDetail.scan_log_id == ScanLog.id, isouter=True)
        .where(
            ScanDetail.stock_code == stock_code,
            ScanDetail.trading_mode == mode,
            ScanDetail.phase.in_(
                ["ai_pass", "ai_block", "signal", "quality_block",
                 "quality_pass", "risk_block", "entry", "regime_blocked"]
            ),
        )
    )

    if phase:
        query = query.where(ScanDetail.phase == phase)

    query = query.order_by(ScanDetail.created_at.desc()).limit(limit)
    results = (await db.execute(query)).all()

    items = [
        ScanDetailResponse(
            id=r.ScanDetail.id,
            scan_log_id=r.ScanDetail.scan_log_id,
            stock_code=r.ScanDetail.stock_code,
            stock_name=r.ScanDetail.stock_name,
            phase=r.ScanDetail.phase,
            signals=r.ScanDetail.signals,
            block_reason=r.ScanDetail.block_reason,
            score=r.ScanDetail.score,
            detail=r.ScanDetail.detail,
            ai_decision_id=r.ScanDetail.ai_decision_id,
            price_at_event=r.ScanDetail.price_at_event,
            price_after_5m=r.ScanDetail.price_after_5m,
            price_after_10m=r.ScanDetail.price_after_10m,
            context=r.ScanDetail.context,
            strategy_type=r.ScanDetail.strategy_type or r.log_strategy_type,
            created_at=r.ScanDetail.created_at,
        )
        for r in results
    ]

    return ListResponse(items=items)
