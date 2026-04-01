"""멀티 전략 오케스트레이터 — 복수 전략을 asyncio task로 동시 실행"""

import asyncio
import importlib

import redis.asyncio as aioredis
import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.setting.repository import SettingRepository
from app.external.kis.auth import KisAuth, get_trading_mode
from app.external.kis.domestic_stock import KisDomesticStock
from app.external.kis.rest_client import KisRestClient
from app.worker.engine.global_risk_manager import GlobalRiskManager
from app.worker.engine.shared_order_gateway import SharedOrderGateway

logger = structlog.get_logger()

ENGINE_REGISTRY: dict[str, tuple[str, str]] = {
    "swing": ("app.worker.swing.engine", "SwingEngine"),
    "swing_momentum": ("app.worker.swing.engine", "SwingEngine"),
    "swing_rsi_momentum": ("app.worker.swing.engine", "SwingEngine"),
    "scalping": ("app.worker.engine.engine", "TradingEngine"),
    "default": ("app.worker.engine.engine", "TradingEngine"),
}

TICK_BASED_STRATEGIES = {"scalping", "default"}


def _load_engine_class(strategy_type: str):
    entry = ENGINE_REGISTRY.get(strategy_type)
    if not entry:
        logger.warning("미등록 전략, 기본 엔진 사용", strategy_type=strategy_type)
        entry = ENGINE_REGISTRY["swing"]
    module_path, class_name = entry
    module = importlib.import_module(module_path)
    return getattr(module, class_name)


class MultiStrategyEngine:
    """멀티 전략 오케스트레이터"""

    def __init__(self, db: AsyncSession, redis_client: aioredis.Redis) -> None:
        self._db = db
        self._redis = redis_client
        self._tasks: list[asyncio.Task] = []

    async def start(self) -> None:
        # 1. 활성 전략 목록 로드
        repo = SettingRepository(self._db)
        active_configs = await repo.find_active_strategy_configs("strategy")

        if not active_configs:
            logger.warning("활성 전략 없음, 대기 모드")
            while True:
                await asyncio.sleep(3600)

        # 2. 자금 배분 계산
        allocations = {}
        for cfg in active_configs:
            st = cfg.config.get("strategy_type", "swing")
            allocations[st] = cfg.config.get("capital_allocation_pct", 1.0 / len(active_configs))

        # 3. KIS 클라이언트 초기화
        mode = await get_trading_mode(self._redis)
        auth = KisAuth(redis_client=self._redis, mode=mode)
        kis_stock = KisDomesticStock(KisRestClient(auth))

        # 4. 공유 인프라 생성
        order_gateway = SharedOrderGateway(kis_stock, self._db)
        global_risk = GlobalRiskManager(
            total_capital=10_000_000,
            allocations=allocations,
        )

        # 5. 전략별 엔진 인스턴스 생성 + asyncio task 실행
        logger.info(
            "멀티 전략 엔진 시작",
            strategies=[cfg.config.get("strategy_type") for cfg in active_configs],
            allocations=allocations,
        )

        for cfg in active_configs:
            strategy_type = cfg.config.get("strategy_type", "swing")
            engine_cls = _load_engine_class(strategy_type)
            engine = engine_cls(
                self._db,
                self._redis,
                strategy_config=cfg.config,
                order_gateway=order_gateway,
            )
            task = asyncio.create_task(
                self._run_engine(engine, strategy_type),
                name=f"engine-{strategy_type}",
            )
            self._tasks.append(task)

        await asyncio.gather(*self._tasks, return_exceptions=True)

    async def _run_engine(self, engine, strategy_type: str) -> None:
        try:
            await engine.start()
        except asyncio.CancelledError:
            if hasattr(engine, "stop"):
                await engine.stop()
        except Exception as e:
            logger.error("전략 엔진 비정상 종료", strategy_type=strategy_type, error=str(e))

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
