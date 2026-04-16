"""KIS WebSocket 메시지 핸들러 (파싱 + Redis Streams 발행)"""

from datetime import datetime, timezone

import redis.asyncio as aioredis
import structlog

from app.worker.trading.core.defaults import STREAM_KEY, STREAM_MAXLEN

logger = structlog.get_logger().bind(strategy="collector")


class MessageHandler:
    """WebSocket 메시지 → Redis Streams 발행"""

    def __init__(self, redis_client: aioredis.Redis) -> None:
        self._redis = redis_client
        self._buffer: list[dict] = []
        self._last_flush_at = datetime.now(timezone.utc)

    async def handle(self, parsed: dict) -> None:
        """파싱된 메시지를 Redis Streams에 발행"""
        msg_type = parsed.get("type")

        if msg_type == "tick":
            current_price = parsed["current_price"]
            # Redis Streams에 발행 (틱 기반 스캘핑 신호용 확장 필드 포함)
            await self._redis.xadd(
                STREAM_KEY,
                {
                    "stock_code": parsed["stock_code"],
                    "current_price": str(current_price),
                    "volume": str(parsed.get("volume", 0)),
                    "accumulated_volume": str(parsed.get("accumulated_volume", 0)),
                    "accumulated_trade_value": str(parsed.get("accumulated_trade_value", 0)),
                    "time": parsed.get("time", ""),
                    "open_price": str(parsed.get("open_price", current_price)),
                    "high_price": str(parsed.get("high_price", current_price)),
                    "low_price": str(parsed.get("low_price", current_price)),
                    "execution_strength": str(parsed.get("execution_strength", 0.0)),
                    "buy_count": str(parsed.get("buy_count", 0)),
                    "sell_count": str(parsed.get("sell_count", 0)),
                    "net_buy_count": str(parsed.get("net_buy_count", 0)),
                    "total_buy_qty": str(parsed.get("total_buy_qty", 0)),
                    "total_sell_qty": str(parsed.get("total_sell_qty", 0)),
                    "trade_sign": parsed.get("trade_sign", ""),
                },
                maxlen=STREAM_MAXLEN,
            )

            # 벌크 저장 버퍼에 추가
            self._buffer.append(
                {
                    "stock_code": parsed["stock_code"],
                    "price": current_price,
                    "volume": parsed.get("volume", 0),
                    "high_price": parsed.get("high_price", current_price),
                    "low_price": parsed.get("low_price", current_price),
                    "recorded_at": datetime.now(timezone.utc).isoformat(),
                }
            )

    def get_and_clear_buffer(self) -> list[dict]:
        """DB 벌크 저장용 버퍼 반환 후 초기화"""
        buffer = self._buffer.copy()
        self._buffer.clear()
        return buffer
