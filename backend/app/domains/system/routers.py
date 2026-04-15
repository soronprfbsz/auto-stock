"""시스템 상태 및 엔진 제어 API"""

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends

from app.common.dependency import get_redis
from app.config import settings
from app.domains.system.schemas import TradingModeRequest

router = APIRouter()

ENGINE_STATUS_KEY = "engine:status"
TRADING_MODE_KEY = "system:trading_mode"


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
    """거래 모드 변경 — reload 신호로 엔진 재생성"""
    new_mode = request.mode
    if new_mode not in ("real", "mock"):
        from app.common.exceptions import ValidationError

        raise ValidationError("mode는 'real' 또는 'mock'만 가능합니다.")

    await redis.set(TRADING_MODE_KEY, new_mode)
    await redis.publish("engine:reload", "mode_changed")

    return {"mode": new_mode, "isReal": new_mode == "real"}


@router.post("/engine/start")
async def start_engine(redis: aioredis.Redis = Depends(get_redis)) -> dict:
    """매매 엔진 시작 — 글로벌 kill switch 해제 + reload 트리거"""
    await redis.set(ENGINE_STATUS_KEY, "running")
    await redis.publish("engine:reload", "engine_start")
    return {"status": "running", "message": "매매 엔진 시작 요청됨"}


@router.post("/engine/stop")
async def stop_engine(redis: aioredis.Redis = Depends(get_redis)) -> dict:
    """매매 엔진 중지 — 글로벌 kill switch 설정 + reload 트리거로 즉시 정지.

    중지 상태에서는 스캔/매수/매도/청산 전부 작동하지 않는다.
    """
    await redis.set(ENGINE_STATUS_KEY, "stopped")
    await redis.publish("engine:reload", "engine_stop")
    return {"status": "stopped", "message": "매매 엔진 중지 요청됨"}


@router.get("/engine/status")
async def get_engine_status(redis: aioredis.Redis = Depends(get_redis)) -> dict:
    """매매 엔진 상태 조회. 기본값 'running'."""
    status = await redis.get(ENGINE_STATUS_KEY) or "running"
    return {"status": status}
