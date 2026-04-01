import redis.asyncio as aioredis
from fastapi import APIRouter, Depends

from app.api.dashboard.schema import EngineStatusResponse
from app.api.dashboard.service import DashboardService
from app.common.dependency import get_redis

router = APIRouter()


@router.get("/status", response_model=EngineStatusResponse)
async def get_status(redis: aioredis.Redis = Depends(get_redis)):
    service = DashboardService(redis)
    return EngineStatusResponse(**(await service.get_engine_status()))
