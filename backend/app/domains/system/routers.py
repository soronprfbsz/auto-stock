"""시스템 상태 및 엔진 제어 API"""

import asyncio
import json

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dependency import get_db, get_redis
from app.config import settings
from app.domains.stock.models import Stock
from app.domains.system.schemas import (
    MarketIndexResponse,
    MarketIndicesResponse,
    TradingModeRequest,
)
from app.external.kis.auth import get_trading_mode as _get_trading_mode
from app.external.kis.factory import create_kis_stock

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


@router.get("/market-indices", response_model=MarketIndicesResponse)
async def get_market_indices(
    redis: aioredis.Redis = Depends(get_redis),
) -> MarketIndicesResponse:
    """KOSPI / KOSDAQ 현재 지수 + 등락률"""
    kis_stock = await create_kis_stock(redis)
    kospi_raw, kosdaq_raw = await asyncio.gather(
        kis_stock.get_index_price("0001"),
        kis_stock.get_index_price("1001"),
    )
    return MarketIndicesResponse(
        kospi=MarketIndexResponse(
            code="0001",
            name="KOSPI",
            value=kospi_raw.value,
            change=kospi_raw.change,
            change_rate=kospi_raw.change_rate,
        ),
        kosdaq=MarketIndexResponse(
            code="1001",
            name="KOSDAQ",
            value=kosdaq_raw.value,
            change=kosdaq_raw.change,
            change_rate=kosdaq_raw.change_rate,
        ),
    )


@router.get("/scalping/blacklist")
async def get_scalping_blacklist(
    redis: aioredis.Redis = Depends(get_redis),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """스캘핑 엔진의 당일 차단 종목 목록.

    - loss_streak_blocked: 연속 N회 손절로 당일 영구 차단 (최고 우선)
    - loss_streak_warning: 1회 손절 상태(경고) — 1회 더 손절 시 차단
    - evaluator_blocked: 하락 추세/5일선 하회 등 사전 게이트 차단 (시한부)
    """
    mode = await _get_trading_mode(redis)
    raw = await redis.get(f"scalping:blacklist:{mode}")
    empty = {
        "updatedAt": None,
        "tradingMode": mode,
        "lossStreakBlocked": [],
        "lossStreakWarning": [],
        "evaluatorBlocked": [],
    }
    if not raw:
        return empty
    try:
        data = json.loads(raw)
    except Exception:
        return empty

    # 종목명 resolve (배치 JOIN)
    codes = {
        item["stock_code"]
        for bucket in (
            data.get("loss_streak_blocked") or [],
            data.get("loss_streak_warning") or [],
            data.get("evaluator_blocked") or [],
        )
        for item in bucket
        if item.get("stock_code")
    }
    name_map: dict[str, str] = {}
    if codes:
        result = await db.execute(select(Stock.stock_code, Stock.stock_name).where(Stock.stock_code.in_(codes)))
        name_map = {row.stock_code: row.stock_name for row in result.all()}

    def _hydrate(items: list[dict]) -> list[dict]:
        return [{**item, "stockName": name_map.get(item.get("stock_code", ""), "")} for item in items]

    return {
        "updatedAt": data.get("updated_at"),
        "tradingMode": data.get("trading_mode", mode),
        "lossStreakBlocked": _hydrate(data.get("loss_streak_blocked") or []),
        "lossStreakWarning": _hydrate(data.get("loss_streak_warning") or []),
        "evaluatorBlocked": _hydrate(data.get("evaluator_blocked") or []),
    }
