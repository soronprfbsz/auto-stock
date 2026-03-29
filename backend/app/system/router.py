"""시스템 상태 및 엔진 제어 API"""

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends

from app.config import settings

router = APIRouter()

ENGINE_STATUS_KEY = "engine:status"


async def get_redis() -> aioredis.Redis:
    client = aioredis.from_url(settings.redis_url, decode_responses=True)
    try:
        yield client
    finally:
        await client.aclose()


@router.get("/health")
async def health_check() -> dict:
    """헬스체크 엔드포인트"""
    return {"status": "ok"}


@router.post("/engine/start")
async def start_engine(redis: aioredis.Redis = Depends(get_redis)) -> dict:
    """매매 엔진 시작 플래그 설정"""
    await redis.set(ENGINE_STATUS_KEY, "running")
    return {"status": "started", "message": "매매 엔진 시작 요청됨"}


@router.post("/engine/stop")
async def stop_engine(redis: aioredis.Redis = Depends(get_redis)) -> dict:
    """매매 엔진 중지 플래그 설정"""
    await redis.set(ENGINE_STATUS_KEY, "stopped")
    return {"status": "stopped", "message": "매매 엔진 중지 요청됨"}


@router.get("/engine/status")
async def get_engine_status(redis: aioredis.Redis = Depends(get_redis)) -> dict:
    """매매 엔진 상태 조회"""
    status = await redis.get(ENGINE_STATUS_KEY) or "unknown"
    return {"status": status}
