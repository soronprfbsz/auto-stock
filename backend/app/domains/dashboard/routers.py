import redis.asyncio as aioredis
from fastapi import APIRouter, Depends

from app.common.dependency import get_redis
from app.domains.dashboard.schemas import EngineStatusResponse
from app.domains.dashboard.services import DashboardService

router = APIRouter()


@router.get("/status", response_model=EngineStatusResponse)
async def get_status(redis: aioredis.Redis = Depends(get_redis)):
    service = DashboardService(redis)
    return EngineStatusResponse(**(await service.get_engine_status()))
