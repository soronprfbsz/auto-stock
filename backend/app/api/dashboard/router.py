from collections.abc import AsyncGenerator

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dependency import get_db
from app.config import settings
from app.api.dashboard.schema import DashboardSummaryResponse, EngineStatusResponse
from app.api.dashboard.service import DashboardService

router = APIRouter()


async def get_redis() -> AsyncGenerator[aioredis.Redis, None]:
    client = aioredis.from_url(settings.redis_url, decode_responses=True)
    try:
        yield client
    finally:
        await client.aclose()


@router.get("/summary", response_model=DashboardSummaryResponse)
async def get_summary(db: AsyncSession = Depends(get_db)):
    service = DashboardService(db)
    return DashboardSummaryResponse(**(await service.get_summary()))


@router.get("/status", response_model=EngineStatusResponse)
async def get_status(db: AsyncSession = Depends(get_db), redis: aioredis.Redis = Depends(get_redis)):
    service = DashboardService(db, redis)
    return EngineStatusResponse(**(await service.get_engine_status()))
