"""시스템 상태 및 엔진 제어 API"""

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends

from app.common.schema import CamelModel
from app.config import settings

router = APIRouter()

ENGINE_STATUS_KEY = "engine:status"
TRADING_MODE_KEY = "system:trading_mode"


class TradingModeRequest(CamelModel):
    """거래 모드 변경 요청"""

    mode: str  # "real" | "mock"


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


@router.get("/trading-mode")
async def get_trading_mode(redis: aioredis.Redis = Depends(get_redis)) -> dict:
    """현재 거래 모드 조회"""
    mode = await redis.get(TRADING_MODE_KEY) or settings.kis_default_mode
    return {"mode": mode, "isReal": mode == "real"}


@router.post("/trading-mode")
async def set_trading_mode(
    request: TradingModeRequest,
    redis: aioredis.Redis = Depends(get_redis),
) -> dict:
    """거래 모드 변경 — 엔진 자동 중지 후 전환"""
    new_mode = request.mode
    if new_mode not in ("real", "mock"):
        from fastapi import HTTPException

        raise HTTPException(status_code=400, detail="mode는 'real' 또는 'mock'만 가능합니다.")

    # 1. 엔진 중지
    await redis.set(ENGINE_STATUS_KEY, "stopped")

    # 2. 모드 저장
    await redis.set(TRADING_MODE_KEY, new_mode)

    return {"mode": new_mode, "isReal": new_mode == "real", "engineStopped": True}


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
