"""Trading Engine 프로세스 진입점 — MultiStrategyEngine 실행"""

import asyncio
import socket

import redis.asyncio as aioredis
import structlog

import app.bootstrap  # noqa: F401 — 로깅 KST 설정 (모든 import보다 먼저)
from app.common.database import async_session_factory, import_models
from app.config import settings

logger = structlog.get_logger()


def _keepalive_options() -> dict[int, int] | None:
    """TCP keepalive 튜닝 (Linux). 죽은 연결을 ~60초 내 OS가 감지하게 한다."""
    options: dict[int, int] = {}
    for attr, value in (("TCP_KEEPIDLE", 30), ("TCP_KEEPINTVL", 10), ("TCP_KEEPCNT", 3)):
        opt = getattr(socket, attr, None)
        if opt is not None:
            options[opt] = value
    return options or None


async def run() -> None:
    import_models()
    logger.info("Trading Engine 프로세스 시작 (멀티 전략 모드)")

    # socket_keepalive + health_check_interval: reload 구독(pubsub) 연결이
    # NAT/idle 타임아웃으로 half-open되는 것을 막고, 죽으면 빠르게 예외를 발생시켜
    # StrategyLoader.watch_reload가 재구독하도록 한다.
    redis_client = aioredis.from_url(
        settings.redis_url,
        decode_responses=True,
        socket_keepalive=True,
        socket_keepalive_options=_keepalive_options(),
        health_check_interval=30,
        socket_connect_timeout=5,
    )

    async with async_session_factory() as db:
        from app.worker.trading.core.multi_engine import MultiStrategyEngine

        engine = MultiStrategyEngine(db, redis_client)
        try:
            await engine.start()
        except KeyboardInterrupt:
            await engine.stop()
        finally:
            await redis_client.aclose()


if __name__ == "__main__":
    asyncio.run(run())
