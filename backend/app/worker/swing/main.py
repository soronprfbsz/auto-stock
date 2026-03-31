"""스윙 매매 엔진 프로세스 진입점"""

import asyncio

import redis.asyncio as aioredis
import structlog

from app.common.database import async_session_factory, import_models
from app.config import settings
from app.middleware.logging import setup_logging
from app.worker.swing.engine import SwingEngine

logger = structlog.get_logger()


async def run() -> None:
    setup_logging(settings.app_env)
    import_models()
    logger.info("스윙 엔진 프로세스 시작")

    redis_client = aioredis.from_url(settings.redis_url, decode_responses=True)

    async with async_session_factory() as db:
        engine = SwingEngine(db, redis_client)
        try:
            await engine.start()
        except KeyboardInterrupt:
            pass
        finally:
            await redis_client.aclose()


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
