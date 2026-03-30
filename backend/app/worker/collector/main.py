"""데이터 수집 프로세스 엔트리포인트"""

import asyncio

import redis.asyncio as aioredis
import structlog

from app.common.database import async_session_factory
from app.config import settings
from app.worker.collector.collector import DataCollector
from app.external.kis.auth import KisAuth, get_trading_mode
from app.external.kis.domestic_stock import KisDomesticStock
from app.external.kis.rest_client import KisRestClient
from app.api.screener.screener import StockScreener
from app.api.setting.repository import SettingRepository

logger = structlog.get_logger()


async def run() -> None:
    redis_client = aioredis.from_url(settings.redis_url, decode_responses=True)
    async with async_session_factory() as db:
        collector = DataCollector(db, redis_client)

        if settings.screener_enabled:
            mode = await get_trading_mode(redis_client)
            auth = KisAuth(redis_client=redis_client, mode=mode)
            rest_client = KisRestClient(auth)
            kis_stock = KisDomesticStock(rest_client)

            repo = SettingRepository(db)
            screener_cfg = await repo.find_active_strategy_config("strategy")
            screener_config = {}
            if screener_cfg and screener_cfg.config.get("screener"):
                screener_config = screener_cfg.config["screener"]

            screener = StockScreener(kis_stock, screener_config)
            collector.set_screener(screener)
            logger.info("스크리너 활성화", config=screener_config)

        await collector.start()


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
