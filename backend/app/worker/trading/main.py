"""Trading Engine 프로세스 진입점 — MultiStrategyEngine 실행"""

import asyncio

import redis.asyncio as aioredis
import structlog

from app.common.database import async_session_factory, import_models
from app.config import settings
from app.middleware.logging import setup_logging

logger = structlog.get_logger()


async def run() -> None:
    setup_logging(settings.app_env)
    import_models()
    logger.info("Trading Engine 프로세스 시작 (멀티 전략 모드)")

    redis_client = aioredis.from_url(settings.redis_url, decode_responses=True)

    async with async_session_factory() as db:
        from app.worker.trading.multi_engine import MultiStrategyEngine

        engine = MultiStrategyEngine(db, redis_client)
        try:
            await engine.start()
        except KeyboardInterrupt:
            await engine.stop()
        finally:
            await redis_client.aclose()


if __name__ == "__main__":
    asyncio.run(run())
