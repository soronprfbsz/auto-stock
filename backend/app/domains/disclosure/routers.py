"""공시 분석 API"""

from datetime import datetime

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dependency import get_db, get_redis
from app.common.schema import PaginatedResponse
from app.domains.disclosure.schemas import CollectResultResponse, DisclosureResponse
from app.domains.disclosure.services import DisclosureService
from app.external.kis.auth import get_trading_mode

router = APIRouter()


@router.get("", response_model=PaginatedResponse[DisclosureResponse])
async def get_disclosures(
    page: int = Query(1, ge=1),
    per_page: int = Query(20, alias="perPage", ge=1, le=100),
    stock_code: str = Query(None, alias="stockCode"),
    scored_only: bool = Query(False, alias="scoredOnly"),
    strategy_type: str = Query(None, alias="strategyType"),
    status: str = Query(None),
    date_from: datetime | None = Query(None, alias="from"),
    date_to: datetime | None = Query(None, alias="to"),
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
):
    """매수 대상 목록 조회 (전략별, 상태별, 기간별 필터 지원)"""
    mode = await get_trading_mode(redis)
    service = DisclosureService(db, trading_mode=mode)
    items, total = await service.get_paginated(
        page,
        per_page,
        stock_code,
        scored_only,
        strategy_type=strategy_type,
        status=status,
        date_from=date_from,
        date_to=date_to,
    )
    return PaginatedResponse[DisclosureResponse](
        items=items,
        pagination={
            "page": page,
            "per_page": per_page,
            "total_count": total,
            "total_pages": (total + per_page - 1) // per_page,
        },
    )


@router.post("/collect", response_model=CollectResultResponse)
async def collect_and_analyze(
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
):
    """수동 공시 수집 + AI 분석 트리거"""
    mode = await get_trading_mode(redis)
    service = DisclosureService(db, trading_mode=mode)
    return await service.collect_and_analyze()
