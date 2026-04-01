"""Trading Engine 프로세스 진입점 — 활성 전략에 따라 엔진 선택 실행"""

import asyncio

import redis.asyncio as aioredis
import structlog

from app.api.setting.repository import SettingRepository
from app.common.database import async_session_factory, import_models
from app.config import settings
from app.middleware.logging import setup_logging

logger = structlog.get_logger()

# ── 엔진 레지스트리 ──────────────────────────────────────────────
# strategy_type → (엔진 import 경로, 클래스명)
# 새 전략 추가 시 여기에 등록만 하면 됨

ENGINE_REGISTRY: dict[str, tuple[str, str]] = {
    "swing": ("app.worker.swing.engine", "SwingEngine"),
    "scalping": ("app.worker.engine.engine", "TradingEngine"),
    "default": ("app.worker.engine.engine", "TradingEngine"),
}

# 실시간 틱 수집이 필요한 전략 타입
TICK_BASED_STRATEGIES = {"scalping", "default"}


def _load_engine_class(strategy_type: str):
    """레지스트리에서 엔진 클래스를 동적 로드"""
    entry = ENGINE_REGISTRY.get(strategy_type)
    if not entry:
        logger.warning("미등록 전략, 기본 엔진 사용", strategy_type=strategy_type)
        entry = ENGINE_REGISTRY["swing"]

    module_path, class_name = entry
    import importlib
    module = importlib.import_module(module_path)
    return getattr(module, class_name)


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

        # 레지스트리에서 엔진 클래스 로드
        engine_cls = _load_engine_class(strategy_type)
        engine = engine_cls(db, redis_client)
        logger.info("엔진 시작", engine=engine_cls.__name__, strategy_type=strategy_type)

        try:
            await engine.start()
        except KeyboardInterrupt:
            if hasattr(engine, "stop"):
                await engine.stop()
        finally:
            await redis_client.aclose()


if __name__ == "__main__":
    asyncio.run(run())
