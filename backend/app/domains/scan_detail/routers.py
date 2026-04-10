"""스크리닝 상세 API"""

from datetime import datetime, timedelta

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, Query
from sqlalchemy import func as sa_func
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dependency import get_db, get_redis
from app.common.schema import ListResponse, PaginatedResponse, Pagination
from app.common.utils.strategy_filter import parse_strategy_types
from app.domains.scan_detail.models import ScanDetail
from app.domains.scan_detail.schemas import ScanDetailResponse
from app.domains.scan_log.models import ScanLog
from app.external.kis.auth import get_trading_mode

router = APIRouter()


@router.get("", response_model=ListResponse[ScanDetailResponse])
async def get_scan_details(
    scan_log_id: str = Query(..., alias="scanLogId"),
    phase: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
):
    """특정 스캔의 종목별 상세 조회 — 이전 스캔의 파이프라인 진행도 포함"""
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

    query = query.order_by(ScanDetail.created_at.desc())
    results = (await db.execute(query)).all()

    def _to_response(r):
        return ScanDetailResponse(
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
            pipeline_id=r.ScanDetail.pipeline_id,
            created_at=r.ScanDetail.created_at,
        )

    items = [_to_response(r) for r in results]

    # candidate만 있는 종목의 최근 파이프라인 진행을 이전 scan_log에서 보충
    candidate_only_codes = {r.ScanDetail.stock_code for r in results if r.ScanDetail.phase == "candidate"} - {
        r.ScanDetail.stock_code for r in results if r.ScanDetail.phase != "candidate"
    }

    if candidate_only_codes and results:
        scan_time = results[0].ScanDetail.created_at
        lookback = scan_time - timedelta(minutes=10)
        pipeline_phases = [
            "signal",
            "ai_pass",
            "ai_block",
            "quality_pass",
            "quality_block",
            "risk_block",
        ]
        cross_query = (
            select(ScanDetail, ScanLog.strategy_type.label("log_strategy_type"))
            .join(ScanLog, ScanDetail.scan_log_id == ScanLog.id, isouter=True)
            .where(
                ScanDetail.stock_code.in_(candidate_only_codes),
                ScanDetail.scan_log_id != scan_log_id,
                ScanDetail.phase.in_(pipeline_phases),
                ScanDetail.trading_mode == mode,
                ScanDetail.created_at >= lookback,
                ScanDetail.created_at <= scan_time,
            )
            .order_by(ScanDetail.created_at.desc())
        )
        cross_results = (await db.execute(cross_query)).all()
        items.extend(_to_response(r) for r in cross_results)

    return ListResponse(items=items)


@router.get("/by-stock", response_model=PaginatedResponse[ScanDetailResponse])
async def get_scan_details_by_stock(
    stock_code: str = Query(..., alias="stockCode"),
    strategy_type: str | None = Query(None, alias="strategyType"),
    phase: str | None = Query(None),
    page: int = Query(1, ge=1),
    per_page: int = Query(50, alias="perPage", ge=1, le=200),
    from_dt: datetime | None = Query(None, alias="from"),
    to_dt: datetime | None = Query(None, alias="to"),
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
):
    """종목별 파이프라인 이력 조회 (전체 phase, 페이징, 날짜 필터)"""
    mode = await get_trading_mode(redis)
    effective_strategy = sa_func.coalesce(
        ScanDetail.strategy_type,
        ScanLog.strategy_type,
    )

    base = (
        select(ScanDetail, ScanLog.strategy_type.label("log_strategy_type"))
        .join(ScanLog, ScanDetail.scan_log_id == ScanLog.id, isouter=True)
        .where(ScanDetail.stock_code == stock_code, ScanDetail.trading_mode == mode)
    )
    count_base = (
        select(sa_func.count())
        .select_from(ScanDetail)
        .join(ScanLog, ScanDetail.scan_log_id == ScanLog.id, isouter=True)
        .where(ScanDetail.stock_code == stock_code, ScanDetail.trading_mode == mode)
    )

    types = parse_strategy_types(strategy_type)
    if types:
        cond = effective_strategy == types[0] if len(types) == 1 else effective_strategy.in_(types)
        base = base.where(cond)
        count_base = count_base.where(cond)
    if phase:
        base = base.where(ScanDetail.phase == phase)
        count_base = count_base.where(ScanDetail.phase == phase)
    if from_dt:
        base = base.where(ScanDetail.created_at >= from_dt)
        count_base = count_base.where(ScanDetail.created_at >= from_dt)
    if to_dt:
        base = base.where(ScanDetail.created_at < to_dt)
        count_base = count_base.where(ScanDetail.created_at < to_dt)

    total = (await db.execute(count_base)).scalar() or 0
    results = (
        await db.execute(base.order_by(ScanDetail.created_at.desc()).offset((page - 1) * per_page).limit(per_page))
    ).all()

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
            pipeline_id=r.ScanDetail.pipeline_id,
            created_at=r.ScanDetail.created_at,
        )
        for r in results
    ]

    return PaginatedResponse(
        items=items,
        pagination=Pagination(
            page=page,
            per_page=per_page,
            total_count=total,
            total_pages=(total + per_page - 1) // per_page if total > 0 else 0,
        ),
    )
