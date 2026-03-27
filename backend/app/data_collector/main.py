"""Data Collector 프로세스 진입점"""

import asyncio

import redis.asyncio as aioredis
import structlog

from app.common.database import async_session_factory
from app.config import settings
from app.data_collector.collector import DataCollector
from app.middleware.logging import setup_logging

logger = structlog.get_logger()


async def run() -> None:
    setup_logging(settings.app_env)
    logger.info("Data Collector 프로세스 시작")

    redis_client = aioredis.from_url(settings.redis_url, decode_responses=True)

    async with async_session_factory() as db:
        collector = DataCollector(db, redis_client)
        try:
            await collector.start()
        except KeyboardInterrupt:
            await collector.stop()
        finally:
            await redis_client.aclose()


if __name__ == "__main__":
    asyncio.run(run())
