"""Trading Engine 프로세스 진입점 — 활성 전략에 따라 스캘핑/스윙 엔진 선택 실행"""

import asyncio

import redis.asyncio as aioredis
import structlog

from app.api.setting.repository import SettingRepository
from app.common.database import async_session_factory, import_models
from app.config import settings
from app.middleware.logging import setup_logging

logger = structlog.get_logger()


async def run() -> None:
    setup_logging(settings.app_env)
    import_models()
    logger.info("Trading Engine 프로세스 시작")

    redis_client = aioredis.from_url(settings.redis_url, decode_responses=True)

    async with async_session_factory() as db:
        # DB에서 활성 전략 조회
        repo = SettingRepository(db)
        strategy_cfg = await repo.find_active_strategy_config("strategy")
        strategy_type = "swing"  # 기본값
        if strategy_cfg:
            strategy_type = strategy_cfg.config.get("strategy_type", "swing")

        logger.info("활성 전략 확인", strategy_type=strategy_type)

        if strategy_type == "swing":
            from app.worker.swing.engine import SwingEngine
            engine = SwingEngine(db, redis_client)
            logger.info("스윙 엔진 시작")
        else:
            from app.worker.engine.engine import TradingEngine
            engine = TradingEngine(db, redis_client)
            logger.info("스캘핑 엔진 시작")

        try:
            await engine.start()
        except KeyboardInterrupt:
            if hasattr(engine, "stop"):
                await engine.stop()
        finally:
            await redis_client.aclose()


if __name__ == "__main__":
    asyncio.run(run())
