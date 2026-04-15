"""데이터 수집 프로세스 엔트리포인트"""

import asyncio

import redis.asyncio as aioredis
import structlog

import app.bootstrap  # noqa: F401 — 로깅 KST 설정 (모든 import보다 먼저)
from app.common.database import async_session_factory, import_models
from app.config import settings
from app.domains.screener.services import StockScreener
from app.domains.setting.repositories import SettingRepository
from app.external.kis.auth import KisAuth, get_trading_mode
from app.external.kis.domestic_stock import KisDomesticStock
from app.external.kis.rest_client import KisRestClient
from app.worker.collector.collector import DataCollector
from app.worker.trading.core.multi_engine import TICK_BASED_STRATEGIES

logger = structlog.get_logger().bind(strategy="collector")


async def run() -> None:
    structlog.contextvars.bind_contextvars(strategy="collector")
    import_models()
    redis_client = aioredis.from_url(settings.redis_url, decode_responses=True)
    async with async_session_factory() as db:
        # 활성 전략 확인
        repo = SettingRepository(db)
        active_configs = await repo.find_active_strategy_configs("strategy")
        needs_ticks = any(cfg.config.get("strategy_type", "") in TICK_BASED_STRATEGIES for cfg in active_configs)

        # 틱 기반 전략이 아니면 수집기 대기 모드
        if not needs_ticks:
            logger.info("활성 전략 중 틱 수집 필요 없음, 수집기 대기")
            while True:
                await asyncio.sleep(3600)

        # 스크리너 설정: 틱 기반 전략 중 첫 번째에서 가져옴
        strategy_cfg = next(
            (c for c in active_configs if c.config.get("strategy_type", "") in TICK_BASED_STRATEGIES),
            None,
        )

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
