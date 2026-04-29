"""스크리닝 상세 API"""

from datetime import datetime, timedelta

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dependency import get_db, get_redis
from app.common.schema import ListResponse, PaginatedResponse, Pagination
from app.domains.scan_detail.repositories import ScanDetailRepository
from app.domains.scan_detail.schemas import CandidateSummaryResponse, PipelineEntryResponse, ScanDetailResponse
from app.domains.scan_detail.services import ScanDetailService
from app.external.kis.auth import get_trading_mode

router = APIRouter()


def _to_response(r) -> ScanDetailResponse:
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


@router.get("", response_model=ListResponse[ScanDetailResponse])
async def get_scan_details(
    scan_log_id: str = Query(..., alias="scanLogId"),
    phase: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
):
    """특정 스캔의 종목별 상세 조회 — 이전 스캔의 파이프라인 진행도 포함"""
    mode = await get_trading_mode(redis)
    repo = ScanDetailRepository(db, trading_mode=mode)

    results = await repo.find_by_scan_log(scan_log_id, phase=phase)
    items = [_to_response(r) for r in results]

    # candidate만 있는 종목의 최근 파이프라인 진행을 이전 scan_log에서 보충
    candidate_only_codes = {r.ScanDetail.stock_code for r in results if r.ScanDetail.phase == "candidate"} - {
        r.ScanDetail.stock_code for r in results if r.ScanDetail.phase != "candidate"
    }

    if candidate_only_codes and results:
        scan_time = results[0].ScanDetail.created_at
        lookback = scan_time - timedelta(minutes=10)
        cross_results = await repo.find_cross_scan_phases(
            codes=candidate_only_codes,
            scan_log_id=scan_log_id,
            lookback=lookback,
            scan_time=scan_time,
        )
        items.extend(_to_response(r) for r in cross_results)

    return ListResponse(items=items)


@router.get("/candidates", response_model=PaginatedResponse[CandidateSummaryResponse])
async def get_candidates(
    strategy_type: str | None = Query(None, alias="strategyType"),
    phase: str | None = Query(None, description="comma-separated phase filter"),
    page: int = Query(1, ge=1),
    per_page: int = Query(20, alias="perPage", ge=1, le=100),
    from_dt: datetime | None = Query(None, alias="from"),
    to_dt: datetime | None = Query(None, alias="to"),
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
):
    """후보 종목 통합 조회 — pipeline_id별 최심 phase 기준"""
    mode = await get_trading_mode(redis)
    repo = ScanDetailRepository(db, trading_mode=mode)
    phase_filter = [p.strip() for p in phase.split(",")] if phase else None

    rows, total = await repo.find_candidates_paginated(
        strategy_type=strategy_type,
        phase_filter=phase_filter,
        from_dt=from_dt,
        to_dt=to_dt,
        page=page,
        per_page=per_page,
    )

    items = [
        CandidateSummaryResponse(
            stock_code=r.stock_code,
            stock_name=r.stock_name,
            strategy_type=r.strategy_type or "",
            latest_phase=r.phase,
            latest_score=r.score,
            latest_block_reason=r.block_reason,
            pipeline_id=str(r.pipeline_id) if r.pipeline_id else None,
            price_at_event=r.price_at_event,
            latest_detail=r.detail or "",
            latest_created_at=r.created_at,
            phase_count=r.phase_count,
        )
        for r in rows
    ]

    return PaginatedResponse(
        items=items,
        pagination=Pagination(
            page=page,
            per_page=per_page,
            total_count=total,
            total_pages=-(-total // per_page) if total > 0 else 0,
        ),
    )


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
    repo = ScanDetailRepository(db, trading_mode=mode)

    results, total = await repo.find_by_stock_paginated(
        stock_code=stock_code,
        strategy_type=strategy_type,
        phase=phase,
        from_dt=from_dt,
        to_dt=to_dt,
        page=page,
        per_page=per_page,
    )

    items = [_to_response(r) for r in results]

    return PaginatedResponse(
        items=items,
        pagination=Pagination(
            page=page,
            per_page=per_page,
            total_count=total,
            total_pages=(total + per_page - 1) // per_page if total > 0 else 0,
        ),
    )


@router.get("/by-pipeline/{pipeline_id}", response_model=ListResponse[PipelineEntryResponse])
async def get_scan_details_by_pipeline(
    pipeline_id: str,
    scan_log_id: str | None = Query(default=None, alias="scanLogId"),
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
):
    """pipeline_id 에 속한 PipelineEntry + 결합된 Disclosure 필드 반환.

    scanLogId 를 주면 해당 ScanLog 의 시간 윈도우(같은 전략의 다음 ScanLog
    직전까지)로 슬라이스. 실시간 전략에서 한 종목의 하루 누적 파이프라인을
    특정 스크리닝 사이클로 잘라 보여줄 때 사용.
    """
    mode = await get_trading_mode(redis)
    service = ScanDetailService(db, trading_mode=mode)
    items = await service.get_pipeline_entries(pipeline_id, scan_log_id=scan_log_id)
    return ListResponse(items=items)
