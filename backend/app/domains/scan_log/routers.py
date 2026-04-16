"""스크리닝 로그 API"""

from datetime import datetime

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dependency import get_db, get_redis
from app.common.schema import ListResponse, PaginatedResponse, Pagination
from app.domains.scan_log.repositories import ScanLogRepository
from app.domains.scan_log.schemas import ScanLogResponse, StrategyFunnelResponse
from app.external.kis.auth import get_trading_mode

router = APIRouter()

REALTIME_STRATEGIES = {"scalping", "scalping_momentum", "daytrading"}
SCHEDULED_STRATEGIES = {"swing", "swing_rsi_momentum", "closing_price", "breakout", "pullback"}


@router.get("/funnel-summary", response_model=ListResponse[StrategyFunnelResponse])
async def get_funnel_summary(
    tab: str = Query("scheduled", pattern="^(scheduled|realtime)$"),
    from_dt: datetime | None = Query(None, alias="from"),
    to_dt: datetime | None = Query(None, alias="to"),
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
):
    """전략별 퍼널 요약 (scheduled / realtime 탭 분리)"""
    mode = await get_trading_mode(redis)
    repo = ScanLogRepository(db, trading_mode=mode)

    if tab == "realtime":
        rows = await repo.get_realtime_funnel_summary(from_dt, to_dt, list(REALTIME_STRATEGIES))
    else:
        rows = await repo.get_funnel_summary(from_dt, to_dt, list(SCHEDULED_STRATEGIES))

    config_map = await repo.get_strategy_config_map()

    items = []
    for row in rows:
        data = row if isinstance(row, dict) else dict(row._mapping)
        st = data["strategy_type"]
        cfg = config_map.get(st)
        items.append(
            StrategyFunnelResponse(
                strategy_type=st,
                strategy_label=cfg.display_name if cfg else None,
                strategy_color=cfg.color if cfg else None,
                total_scanned=data.get("total_scanned") or 0,
                candidates_found=data.get("candidates_found") or 0,
                filter_passed=data.get("filter_passed") or 0,
                candidates_passed=data.get("candidates_passed") or 0,
                scan_count=data.get("scan_count") or 0,
                latest_scanned_at=data.get("latest_scanned_at"),
            )
        )

    return ListResponse(items=items)


@router.get("", response_model=PaginatedResponse[ScanLogResponse])
async def get_scan_logs(
    page: int = Query(1, ge=1),
    per_page: int = Query(20, alias="perPage", ge=1, le=100),
    strategy_type: str | None = Query(None, alias="strategyType"),
    from_dt: datetime | None = Query(None, alias="from"),
    to_dt: datetime | None = Query(None, alias="to"),
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
):
    """스크리닝 로그 조회"""
    mode = await get_trading_mode(redis)
    repo = ScanLogRepository(db, trading_mode=mode)

    logs, total = await repo.find_paginated(page, per_page, strategy_type, from_dt, to_dt)

    # strategy_config에서 라벨/색상 join
    config_map = await repo.get_strategy_config_map() if logs else {}

    items = [
        ScanLogResponse(
            id=log.id,
            strategy_config_id=log.strategy_config_id,
            strategy_type=log.strategy_type,
            scanned_at=log.scanned_at,
            total_checked=log.total_checked,
            candidates_found=log.candidates_found,
            filter_passed=log.filter_passed,
            candidates_passed=log.candidates_passed,
            status=log.status,
            message=log.message,
            strategy_label=config_map.get(log.strategy_type, None) and config_map[log.strategy_type].display_name,
            strategy_color=config_map.get(log.strategy_type, None) and config_map[log.strategy_type].color,
        )
        for log in logs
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
