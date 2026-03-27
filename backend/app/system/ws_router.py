"""WebSocket 엔드포인트 (실시간 데이터 → 프론트엔드)"""

import asyncio
import json

import redis.asyncio as aioredis
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.config import settings

router = APIRouter()

STREAM_KEYS = {
    "ticks": "stream:market:tick",
    "trades": "stream:signal:trade",
    "signals": "stream:order:result",
}


async def _stream_to_ws(ws: WebSocket, redis_url: str, stream_key: str) -> None:
    """Redis Streams → WebSocket 브릿지"""
    redis_client = aioredis.from_url(redis_url, decode_responses=True)
    last_id = "$"  # 최신 메시지부터

    try:
        while True:
            messages = await redis_client.xread({stream_key: last_id}, count=10, block=1000)
            for stream, entries in messages:
                for msg_id, data in entries:
                    last_id = msg_id
                    await ws.send_json(data)
    except (WebSocketDisconnect, asyncio.CancelledError):
        pass
    finally:
        await redis_client.aclose()


@router.websocket("/ws/ticks")
async def ws_ticks(ws: WebSocket) -> None:
    """실시간 체결가 스트림"""
    await ws.accept()
    await _stream_to_ws(ws, settings.redis_url, STREAM_KEYS["ticks"])


@router.websocket("/ws/trades")
async def ws_trades(ws: WebSocket) -> None:
    """매매 체결 실시간 알림"""
    await ws.accept()
    await _stream_to_ws(ws, settings.redis_url, STREAM_KEYS["trades"])


@router.websocket("/ws/signals")
async def ws_signals(ws: WebSocket) -> None:
    """AI 매매 신호 실시간 알림"""
    await ws.accept()
    await _stream_to_ws(ws, settings.redis_url, STREAM_KEYS["signals"])
