"""멀티 전략 오케스트레이터 — 복수 전략을 asyncio task로 동시 실행 + 핫 리로드"""

import asyncio
import importlib

import redis.asyncio as aioredis
import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.setting.repository import SettingRepository
from app.common.database import async_session_factory
from app.external.kis.auth import KisAuth, get_trading_mode
from app.external.kis.domestic_stock import KisDomesticStock
from app.external.kis.rest_client import KisRestClient
from app.worker.engine.global_risk_manager import GlobalRiskManager
from app.worker.engine.shared_order_gateway import SharedOrderGateway

logger = structlog.get_logger()

ENGINE_REGISTRY: dict[str, tuple[str, str]] = {
    "swing": ("app.worker.swing.engine", "SwingEngine"),
    "swing_rsi_momentum": ("app.worker.swing.engine", "SwingEngine"),
    "closing_price": ("app.worker.closing_price.engine", "ClosingPriceEngine"),
    "breakout": ("app.worker.closing_price.engine", "ClosingPriceEngine"),
    "scalping": ("app.worker.engine.engine", "TradingEngine"),
    "default": ("app.worker.engine.engine", "TradingEngine"),
}

TICK_BASED_STRATEGIES = {"scalping", "default"}

RELOAD_CHANNEL = "engine:reload"


def _load_engine_class(strategy_type: str):
    entry = ENGINE_REGISTRY.get(strategy_type)
    if not entry:
        logger.warning("미등록 전략, 기본 엔진 사용", strategy_type=strategy_type)
        entry = ENGINE_REGISTRY["swing"]
    module_path, class_name = entry
    module = importlib.import_module(module_path)
    return getattr(module, class_name)


class MultiStrategyEngine:
    """멀티 전략 오케스트레이터 — 핫 리로드 지원"""

    def __init__(self, db: AsyncSession, redis_client: aioredis.Redis) -> None:
        self._db = db
        self._redis = redis_client
        self._tasks: list[asyncio.Task] = []
        self._reload_requested = False

    async def start(self) -> None:
        while True:
            self._reload_requested = False
            await self._run_cycle()
            if not self._reload_requested:
                break
            logger.info("전략 설정 변경 감지 — 엔진 재로드 시작")

    async def _run_cycle(self) -> None:
        """활성 전략을 로드하고 실행. reload 신호 시 전부 중지 후 반환."""
        # 1. 활성 전략 목록 로드
        repo = SettingRepository(self._db)
        active_configs = await repo.find_active_strategy_configs("strategy")

        if not active_configs:
            logger.warning("활성 전략 없음, reload 대기")
            await self._wait_for_reload()
            return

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
        self._tasks = []
        self._engine_sessions: list[AsyncSession] = []

        gateway_db = async_session_factory()
        self._engine_sessions.append(gateway_db)
        order_gateway = SharedOrderGateway(kis_stock, gateway_db)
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
        for i, cfg in enumerate(active_configs):
            strategy_type = cfg.config.get("strategy_type", "swing")
            engine_cls = _load_engine_class(strategy_type)
            # 각 엔진에 독립 DB 세션 할당 (AsyncSession 동시 사용 불가)
            engine_db = async_session_factory()
            self._engine_sessions.append(engine_db)
            engine = engine_cls(
                engine_db,
                self._redis,
                strategy_config=cfg.config,
                order_gateway=order_gateway,
            )
            task = asyncio.create_task(
                self._run_engine_with_delay(engine, strategy_type, delay=i * 2),
                name=f"engine-{strategy_type}",
            )
            self._tasks.append(task)

        # reload 감시 task 추가
        reload_task = asyncio.create_task(
            self._watch_reload(), name="reload-watcher",
        )

        # 엔진 tasks + reload watcher 동시 실행
        all_tasks = self._tasks + [reload_task]
        done, pending = await asyncio.wait(all_tasks, return_when=asyncio.FIRST_COMPLETED)

        # reload가 트리거됐으면 모든 엔진 정지
        if self._reload_requested:
            logger.info("전략 엔진 전부 중지 중...")
            for t in pending:
                t.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
        else:
            # 엔진 하나가 비정상 종료한 경우
            reload_task.cancel()
            for t in pending:
                await t

        # 엔진별 독립 세션 정리
        for session in self._engine_sessions:
            try:
                await session.close()
            except Exception:
                pass
        self._engine_sessions.clear()

    async def _watch_reload(self) -> None:
        """Redis Pub/Sub으로 reload 신호를 대기"""
        pubsub = self._redis.pubsub()
        await pubsub.subscribe(RELOAD_CHANNEL)
        try:
            async for message in pubsub.listen():
                if message["type"] == "message":
                    logger.info("전략 리로드 신호 수신", data=message["data"])
                    self._reload_requested = True
                    return
        except asyncio.CancelledError:
            pass
        finally:
            await pubsub.unsubscribe(RELOAD_CHANNEL)
            await pubsub.aclose()

    async def _wait_for_reload(self) -> None:
        """활성 전략 없을 때 reload 신호만 대기"""
        pubsub = self._redis.pubsub()
        await pubsub.subscribe(RELOAD_CHANNEL)
        try:
            async for message in pubsub.listen():
                if message["type"] == "message":
                    self._reload_requested = True
                    return
        except asyncio.CancelledError:
            pass
        finally:
            await pubsub.unsubscribe(RELOAD_CHANNEL)
            await pubsub.aclose()

    async def _run_engine_with_delay(self, engine, strategy_type: str, delay: int = 0) -> None:
        """KIS API 초당 제한 회피를 위해 엔진 시작을 순차 딜레이"""
        if delay > 0:
            logger.info("엔진 시작 대기", strategy_type=strategy_type, delay_sec=delay)
            await asyncio.sleep(delay)
        await self._run_engine(engine, strategy_type)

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
