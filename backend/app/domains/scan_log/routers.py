"""스크리닝 로그 API"""

from datetime import datetime

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dependency import get_db, get_redis
from app.common.schema import PaginatedResponse, Pagination
from app.domains.scan_log.models import ScanLog
from app.domains.scan_log.schemas import ScanLogResponse
from app.domains.setting.models import StrategyConfig
from app.external.kis.auth import get_trading_mode

router = APIRouter()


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
    from sqlalchemy import func

    mode = await get_trading_mode(redis)
    query = select(ScanLog).where(ScanLog.trading_mode == mode)
    count_query = select(func.count()).select_from(ScanLog).where(ScanLog.trading_mode == mode)

    from app.common.utils.strategy_filter import apply_strategy_filter
    query = apply_strategy_filter(query, ScanLog.strategy_type, strategy_type)
    count_query = apply_strategy_filter(count_query, ScanLog.strategy_type, strategy_type)

    if from_dt:
        query = query.where(ScanLog.scanned_at >= from_dt)
        count_query = count_query.where(ScanLog.scanned_at >= from_dt)
    if to_dt:
        query = query.where(ScanLog.scanned_at < to_dt)
        count_query = count_query.where(ScanLog.scanned_at < to_dt)

    total = (await db.execute(count_query)).scalar() or 0
    logs = (await db.execute(
        query.order_by(ScanLog.scanned_at.desc())
        .offset((page - 1) * per_page)
        .limit(per_page)
    )).scalars().all()

    # strategy_config에서 라벨/색상 join
    config_map: dict[str, StrategyConfig] = {}
    if logs:
        configs = (await db.execute(select(StrategyConfig))).scalars().all()
        for c in configs:
            st = c.config.get("strategy_type", "")
            if st:
                config_map[st] = c

    items = [
        ScanLogResponse(
            id=log.id,
            strategy_config_id=log.strategy_config_id,
            strategy_type=log.strategy_type,
            scanned_at=log.scanned_at,
            total_checked=log.total_checked,
            candidates_found=log.candidates_found,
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
            page=page, per_page=per_page, total_count=total,
            total_pages=-(-total // per_page) if total > 0 else 0,
        ),
    )
