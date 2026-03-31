"""데이터 수집 프로세스 엔트리포인트"""

import asyncio

import redis.asyncio as aioredis
import structlog

from app.common.database import async_session_factory, import_models
from app.config import settings
from app.worker.collector.collector import DataCollector
from app.external.kis.auth import KisAuth, get_trading_mode
from app.external.kis.domestic_stock import KisDomesticStock
from app.external.kis.rest_client import KisRestClient
from app.api.screener.screener import StockScreener
from app.api.setting.repository import SettingRepository

logger = structlog.get_logger()

# 틱 기반 데이터 수집이 필요한 전략 타입
TICK_BASED_STRATEGIES = {"scalping", "default"}


async def run() -> None:
    import_models()
    redis_client = aioredis.from_url(settings.redis_url, decode_responses=True)
    async with async_session_factory() as db:
        # 활성 전략 확인
        repo = SettingRepository(db)
        strategy_cfg = await repo.find_active_strategy_config("strategy")
        strategy_type = "scalping"
        if strategy_cfg:
            strategy_type = strategy_cfg.config.get("strategy_type", "scalping")

        # 틱 기반 전략이 아니면 수집기 대기 모드
        if strategy_type not in TICK_BASED_STRATEGIES:
            logger.info(
                "활성 전략이 틱 수집 불필요, 수집기 대기",
                strategy_type=strategy_type,
            )
            # 전략 변경 시 컨테이너가 재시작되므로 무한 대기
            while True:
                await asyncio.sleep(3600)

        collector = DataCollector(db, redis_client)

        if settings.screener_enabled:
            mode = await get_trading_mode(redis_client)
            auth = KisAuth(redis_client=redis_client, mode=mode)
            rest_client = KisRestClient(auth)
            kis_stock = KisDomesticStock(rest_client)

            screener_config = {}
            if strategy_cfg and strategy_cfg.config.get("screener"):
                screener_config = strategy_cfg.config["screener"]

            screener = StockScreener(kis_stock, screener_config)
            collector.set_screener(screener)
            logger.info("스크리너 활성화", config=screener_config)

        await collector.start()


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
