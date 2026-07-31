"""멀티 전략 오케스트레이터 — 복수 전략을 asyncio task로 동시 실행 + 핫 리로드.

이 파일은 오케스트레이션만 담당한다. 세부 책임은 다음 컴포넌트로 분리되어 있다:

- engine_factory.py   : 엔진 라우팅 + 생성 (ENGINE_REGISTRY, _load_engine_class)
- strategy_loader.py  : 활성 전략 config 로드 + reload watcher
- holding_sync.py     : KIS ↔ DB holding 동기화 + 비활성 전략 청산
- scheduler.py        : 주기 배치 task (KIS 동기화, 백필, 보정, 대표 선정)
"""

import asyncio

import redis.asyncio as aioredis
import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.database import async_session_factory
from app.external.kis.auth import KisAuth, get_trading_mode
from app.external.kis.domestic_stock import KisDomesticStock
from app.external.kis.rest_client import KisRestClient
from app.worker.trading.core.engine_factory import (
    ENGINE_REGISTRY,
    TICK_BASED_STRATEGIES,
    _load_engine_class,
    create_engine,
)
from app.worker.trading.core.strategy_loader import RELOAD_CHANNEL, StrategyLoader
from app.worker.trading.executor.capital_manager import CapitalManager
from app.worker.trading.executor.holding_sync import HoldingSync
from app.worker.trading.executor.order_gateway import SharedOrderGateway
from app.worker.trading.executor.trade_verifier import verify_today_trades
from app.worker.trading.jobs.scan_worker import scan_request_listener
from app.worker.trading.jobs.scheduler import (
    daily_universe_labeling,
    periodic_holdings_subscribe,
    periodic_kis_sync,
    periodic_market_index_ingest,
    periodic_price_backfill,
    periodic_trade_reconciliation,
    run_representative_selector,
)

logger = structlog.get_logger()

# engine_factory에서 re-export (외부 테스트/모듈 호환을 위해 유지)
__all__ = [
    "ENGINE_REGISTRY",
    "TICK_BASED_STRATEGIES",
    "_load_engine_class",
    "RELOAD_CHANNEL",
    "MultiStrategyEngine",
    "get_trading_mode",
]


class MultiStrategyEngine:
    """멀티 전략 오케스트레이터 — 핫 리로드 지원"""

    # 시작 직전 strategy_config UPDATE의 reload signal이 listener 미가동으로
    # 유실되는 race를 막기 위한 일회성 backstop publish 지연(초).
    STARTUP_RELOAD_BACKSTOP_DELAY_SEC = 5

    # CapitalManager 초기화(KIS 예수금 조회) 실패 시 사이클 재시도 전 백오프(초).
    # 재시작 직후 inquire-balance 초당한도(EGW00215)가 흔한 원인이라, 즉시 재시도하면
    # 한도에 다시 부딪힌다. 한도 윈도우가 지나도록 대기 후 재시도한다.
    CAPITAL_INIT_RETRY_SEC = 15

    def __init__(self, db: AsyncSession, redis_client: aioredis.Redis) -> None:
        self._db = db
        self._redis = redis_client
        self._tasks: list[asyncio.Task] = []
        self._reload_requested = False
        # 일시적 실패(CapitalManager 초기화 등)로 사이클을 재실행해야 함을 표시.
        # reload 와 구분 — reload 는 설정 변경 재로드, retry 는 동일 설정 재시도.
        self._retry_requested = False
        self._backstop_fired = False
        self._engine_sessions: list[AsyncSession] = []
        # 컴포넌트 (기본 DB를 사용하는 것은 여기에 바인딩)
        self._holding_sync = HoldingSync(db, redis_client)

    async def _startup_reload_backstop(self, delay: int) -> None:
        """첫 사이클 시작 ``delay`` 초 후 일회성 reload publish.

        엔진 시작 직전 strategy_config가 UPDATE되면 routers의 publish가
        trading-engine pubsub listener 미가동 상태에서 유실될 수 있다.
        watch_reload 등록이 끝난 뒤 한 번 더 publish해 새 config를 강제로 재로드.
        """
        if self._backstop_fired or self._reload_requested:
            return
        try:
            await asyncio.sleep(delay)
        except asyncio.CancelledError:
            return
        if self._reload_requested:
            return
        await self._redis.publish(RELOAD_CHANNEL, "startup_backstop")
        self._backstop_fired = True
        logger.info("시작 backstop reload publish", delay_sec=delay)

    async def start(self) -> None:
        while True:
            self._reload_requested = False
            self._retry_requested = False
            await self._run_cycle()
            # reload(설정 변경) 또는 retry(일시적 실패 백오프) 둘 다 아니면 종료.
            # retry 를 break 조건에서 빼야 CapitalManager 초기화 실패가 프로세스 종료→
            # docker 재시작 storm 으로 번지지 않고 사이클이 재실행된다.
            if not self._reload_requested and not self._retry_requested:
                break
            if self._reload_requested:
                logger.info("전략 설정 변경 감지 — 엔진 재로드 시작")

    async def _run_cycle(self) -> None:
        """활성 전략을 로드하고 실행. reload 신호 시 전부 중지 후 반환."""
        loader = StrategyLoader(self._db, self._redis)

        # 0. 글로벌 kill switch 체크 — stopped 상태면 엔진 미생성/청산 없이 대기
        engine_status = await self._redis.get("engine:status")
        if engine_status == "stopped":
            logger.info("engine:status=stopped — 엔진 작동 중지, reload 대기")
            await loader.watch_reload()
            self._reload_requested = loader.reload_requested
            return

        # 1. 활성 전략 목록 로드
        active_configs = await loader.load_active_configs()

        if not active_configs:
            logger.warning("활성 전략 없음, reload 대기")
            await loader.watch_reload()
            self._reload_requested = loader.reload_requested
            return

        # 2. 자금 배분 계산
        allocations = StrategyLoader.compute_allocations(active_configs)

        # 3. KIS 클라이언트 초기화
        mode = await get_trading_mode(self._redis)
        auth = KisAuth(redis_client=self._redis, mode=mode)
        kis_stock = KisDomesticStock(KisRestClient(auth))
        is_mock = mode == "mock"

        # 3.5. KIS↔DB 체결 정합성 검증 — 사이클당 1회 (과거: 엔진별 호출로 알림 폭주)
        await self._verify_trades_once(kis_stock, mode)

        # 4. 전체 holding을 KIS 잔고와 동기화 (유령 holding 정리)
        await self._holding_sync.global_sync(kis_stock, is_mock=is_mock)

        # 4.5. 비활성 전략의 보유 종목 자동 청산
        active_types = {cfg.config.get("strategy_type") for cfg in active_configs}
        await self._liquidate_inactive_holdings(kis_stock, active_types)

        # 5. 공유 인프라 생성
        self._tasks = []
        self._engine_sessions = []

        gateway_db = async_session_factory()
        self._engine_sessions.append(gateway_db)
        order_gateway = SharedOrderGateway(kis_stock, gateway_db, trading_mode=mode)

        # 5-1. CapitalManager 생성 + KIS 예수금 초기화
        capital_manager = CapitalManager(kis_client=kis_stock, allocations=allocations)
        try:
            await capital_manager.initialize()
        except Exception:
            # 주로 재시작 직후 inquire-balance 초당한도(EGW00215). 과거: 그냥 return →
            # start() 가 break → 프로세스 종료 → docker 재시작 → 같은 한도 재충돌(storm).
            # 이미 연 세션을 닫고 백오프 후 사이클을 재시도해 프로세스를 살린다.
            logger.exception("CapitalManager 초기화 실패 — 백오프 후 재시도")
            await self._close_engine_sessions()
            await asyncio.sleep(self.CAPITAL_INIT_RETRY_SEC)
            self._retry_requested = True
            return

        # 6. 전략별 엔진 인스턴스 생성 + asyncio task 실행
        # 익절 기대값이 높은 전략을 먼저 실행 (KIS API 우선권 + 더 짧은 delay)
        active_configs_ordered = sorted(
            active_configs,
            key=lambda c: c.config.get("take_profit_pct") or 0,
            reverse=True,
        )
        logger.info(
            "멀티 전략 엔진 시작",
            strategies=[cfg.config.get("strategy_type") for cfg in active_configs_ordered],
            allocations=allocations,
        )
        for i, cfg in enumerate(active_configs_ordered):
            strategy_type = cfg.config.get("strategy_type", "swing")
            # 각 엔진에 독립 DB 세션 할당 (AsyncSession 동시 사용 불가)
            engine_db = async_session_factory()
            self._engine_sessions.append(engine_db)
            engine = create_engine(
                strategy_type,
                engine_db,
                self._redis,
                strategy_config=cfg.config,
                order_gateway=order_gateway,
                capital_manager=capital_manager,
            )
            task = asyncio.create_task(
                self._run_engine_with_delay(engine, strategy_type, delay=i * 2),
                name=f"engine-{strategy_type}",
            )
            self._tasks.append(task)

        # reload 감시 + 주기적 배치 task 추가
        # 백그라운드 태스크마다 별도 DB 세션 — 동일 세션 공유 시 asyncpg
        # "another operation is in progress" 에러 발생 방지
        sync_db = async_session_factory()
        self._engine_sessions.append(sync_db)
        sync_holding = HoldingSync(sync_db, self._redis)

        backfill_db = async_session_factory()
        self._engine_sessions.append(backfill_db)

        reconcile_db = async_session_factory()
        self._engine_sessions.append(reconcile_db)

        holdings_sub_db = async_session_factory()
        self._engine_sessions.append(holdings_sub_db)

        index_db = async_session_factory()
        self._engine_sessions.append(index_db)

        labeling_db = async_session_factory()
        self._engine_sessions.append(labeling_db)

        reload_task = asyncio.create_task(loader.watch_reload(), name="reload-watcher")
        sync_task = asyncio.create_task(
            periodic_kis_sync(sync_holding, kis_stock, is_mock=is_mock),
            name="kis-sync",
        )
        backfill_task = asyncio.create_task(
            periodic_price_backfill(backfill_db),
            name="price-backfill",
        )
        reconcile_task = asyncio.create_task(
            periodic_trade_reconciliation(reconcile_db, self._redis, kis_stock, is_mock=is_mock),
            name="trade-reconcile",
        )
        selector_task = asyncio.create_task(
            run_representative_selector(async_session_factory, self._engine_sessions, capital_manager),
            name="representative-selector",
        )
        scan_listener_task = asyncio.create_task(
            scan_request_listener(self._redis, async_session_factory),
            name="scan-listener",
        )
        startup_backstop_task = asyncio.create_task(
            self._startup_reload_backstop(self.STARTUP_RELOAD_BACKSTOP_DELAY_SEC),
            name="startup-reload-backstop",
        )
        holdings_sub_task = asyncio.create_task(
            periodic_holdings_subscribe(holdings_sub_db, self._redis),
            name="holdings-subscribe",
        )
        index_ingest_task = asyncio.create_task(
            periodic_market_index_ingest(index_db, kis_stock),
            name="market-index-ingest",
        )
        universe_labeling_task = asyncio.create_task(
            daily_universe_labeling(labeling_db, kis_stock),
            name="universe-labeling",
        )

        # 엔진 tasks + reload watcher + 주기 배치 동시 실행
        all_tasks = self._tasks + [
            reload_task,
            sync_task,
            backfill_task,
            reconcile_task,
            selector_task,
            scan_listener_task,
            startup_backstop_task,
            holdings_sub_task,
            index_ingest_task,
            universe_labeling_task,
        ]
        done, pending = await asyncio.wait(all_tasks, return_when=asyncio.FIRST_COMPLETED)

        # loader가 reload를 감지했으면 오케스트레이터 상태에 반영
        if loader.reload_requested:
            self._reload_requested = True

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
        await self._close_engine_sessions()

    async def _close_engine_sessions(self) -> None:
        """엔진별 독립 DB 세션을 모두 닫고 목록을 비운다. 사이클 정상 종료·재시도 공용."""
        for session in self._engine_sessions:
            try:
                await session.close()
            except Exception:
                pass
        self._engine_sessions.clear()

    async def _verify_trades_once(self, kis_stock: KisDomesticStock, trading_mode: str) -> None:
        """KIS 체결내역 vs DB trade 정합성 검증 — 사이클당 1회.

        이 호출은 과거 SwingEngine·TickEngine startup 마다 발화돼 한 사이클에
        5~6번 텔레그램 알림이 폭주했다. 검증은 KIS/DB 글로벌 상태 점검이라
        엔진별 호출이 본질적으로 불필요 — 오케스트레이터에서 단일 호출로 통합.
        """
        try:
            # self._redis 주입 → 동일 불일치 알림 25h dedup (교차-사이클)
            await verify_today_trades(self._db, kis_stock, trading_mode, redis_client=self._redis)
        except Exception as e:
            logger.error("체결 정합성 검증 실패 (사이클은 계속 진행)", error=str(e))

    # ----- 테스트 호환용 thin wrapper -----

    async def _sync_holdings_with_kis(self, kis_stock: KisDomesticStock, is_mock: bool = False) -> int:
        """KIS 잔고와 DB Holding 동기화. 변경 건수 반환.

        테스트 호환을 위해 wrapper로 유지. 실제 로직은 HoldingSync에 있다.
        """
        return await self._holding_sync.sync_with_kis(kis_stock, is_mock=is_mock)

    async def _liquidate_inactive_holdings(
        self,
        kis_stock: KisDomesticStock,
        active_types: set[str],
    ) -> None:
        """비활성 전략의 보유 종목을 자동 청산.

        테스트 호환을 위해 wrapper로 유지. get_trading_mode는 여기서 호출해야
        multi_engine.get_trading_mode monkeypatch가 동작한다.
        """
        mode = await get_trading_mode(self._redis)
        await self._holding_sync.liquidate_inactive(kis_stock, active_types, mode=mode)

    # ----- 엔진 실행 루프 -----

    async def _run_engine_with_delay(self, engine, strategy_type: str, delay: int = 0) -> None:
        """KIS API 초당 제한 회피를 위해 엔진 시작을 순차 딜레이"""
        structlog.contextvars.bind_contextvars(strategy=strategy_type)
        if delay > 0:
            logger.info("엔진 시작 대기", strategy_type=strategy_type, delay_sec=delay)
            await asyncio.sleep(delay)
        await self._run_engine(engine, strategy_type)

    async def _run_engine(self, engine, strategy_type: str) -> None:
        try:
            await engine.start()
        except asyncio.CancelledError:
            pass
        except Exception as e:
            logger.error("전략 엔진 비정상 종료", strategy_type=strategy_type, error=str(e))
        finally:
            # 엔진 start()가 CancelledError를 자체적으로 삼키고 정상 반환하므로
            # except 분기만으로는 stop()이 누락된다. finally에서 항상 호출해
            # _is_running=False로 내려, _poll_asking_prices 같은 fire-and-forget
            # 백그라운드 task가 reload 후에도 살아남아 누수되는 것을 막는다.
            if hasattr(engine, "stop"):
                await engine.stop()

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
