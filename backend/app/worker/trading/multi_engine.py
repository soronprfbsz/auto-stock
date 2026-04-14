"""멀티 전략 오케스트레이터 — 복수 전략을 asyncio task로 동시 실행 + 핫 리로드"""

import asyncio
import importlib

import redis.asyncio as aioredis
import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.database import async_session_factory
from app.common.stock.code import normalize_stock_code
from app.domains.setting.repositories import SettingRepository
from app.external.kis.auth import KisAuth, get_trading_mode
from app.external.kis.domestic_stock import KisDomesticStock
from app.external.kis.rest_client import KisRestClient
from app.worker.trading.capital_manager import CapitalManager
from app.worker.trading.entry_representative_selector import (
    EntryRepresentativeSelector,
    GROUP_1,
    GROUP_2,
)
from app.worker.trading.shared_order_gateway import SharedOrderGateway

logger = structlog.get_logger()

ENGINE_REGISTRY: dict[str, tuple[str, str]] = {
    "swing": ("app.worker.trading.strategy.swing.engine", "SwingEngine"),
    "swing_rsi_momentum": ("app.worker.trading.strategy.swing.engine", "SwingEngine"),
    "closing_price": ("app.worker.trading.strategy.closing_price.engine", "ClosingPriceEngine"),
    "breakout": ("app.worker.trading.strategy.closing_price.engine", "ClosingPriceEngine"),
    "pullback": ("app.worker.trading.strategy.pullback.engine", "PullbackEngine"),
    "scalping": ("app.worker.trading.strategy.scalping.engine", "TradingEngine"),
    "daytrading": ("app.worker.trading.strategy.daytrading.engine", "DayTradingEngine"),
    "default": ("app.worker.trading.strategy.scalping.engine", "TradingEngine"),
}

TICK_BASED_STRATEGIES = {"scalping", "daytrading", "default"}

RELOAD_CHANNEL = "engine:reload"


def _find_exact_quantity_subset(holdings, target_quantity: int):
    """KIS 총수량과 정확히 일치하는 전략 holding 조합을 찾는다."""
    if target_quantity <= 0:
        return []

    matches = []

    def _search(index: int, selected: list, quantity: int) -> bool:
        if quantity == target_quantity:
            matches.extend(selected)
            return True
        if quantity > target_quantity or index >= len(holdings):
            return False
        for idx in range(index, len(holdings)):
            if _search(idx + 1, [*selected, holdings[idx]], quantity + holdings[idx].quantity):
                return True
        return False

    return matches if _search(0, [], 0) else None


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
            await self._watch_reload()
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

        # 4. 전체 holding을 KIS 잔고와 동기화 (유령 holding 정리)
        is_mock = mode == "mock"
        await self._global_holding_sync(kis_stock, is_mock=is_mock)

        # 4.5. 비활성 전략의 보유 종목 자동 청산
        active_types = {cfg.config.get("strategy_type") for cfg in active_configs}
        await self._liquidate_inactive_holdings(kis_stock, active_types)

        # 5. 공유 인프라 생성
        self._tasks = []
        self._engine_sessions: list[AsyncSession] = []

        gateway_db = async_session_factory()
        self._engine_sessions.append(gateway_db)
        order_gateway = SharedOrderGateway(kis_stock, gateway_db, trading_mode=mode)

        # 5-1. CapitalManager 생성 + KIS 예수금 초기화
        capital_manager = CapitalManager(kis_client=kis_stock, allocations=allocations)
        try:
            await capital_manager.initialize()
        except Exception:
            logger.exception("CapitalManager 초기화 실패 — 이번 사이클 스킵")
            return

        # 6. 엔진 상태를 running으로 복원 (reload 후 자동 재개)
        await self._redis.set("engine:status", "running")

        # 7. 전략별 엔진 인스턴스 생성 + asyncio task 실행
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
            engine._capital_manager = capital_manager
            task = asyncio.create_task(
                self._run_engine_with_delay(engine, strategy_type, delay=i * 2),
                name=f"engine-{strategy_type}",
            )
            self._tasks.append(task)

        # reload 감시 + 주기적 KIS 동기화 task 추가
        reload_task = asyncio.create_task(
            self._watch_reload(),
            name="reload-watcher",
        )
        sync_task = asyncio.create_task(
            self._periodic_kis_sync(kis_stock, is_mock=is_mock),
            name="kis-sync",
        )
        backfill_task = asyncio.create_task(
            self._periodic_price_backfill(),
            name="price-backfill",
        )
        reconcile_task = asyncio.create_task(
            self._periodic_trade_reconciliation(kis_stock, is_mock=is_mock),
            name="trade-reconcile",
        )
        selector_task = asyncio.create_task(
            self._run_representative_selector(capital_manager),
            name="representative-selector",
        )

        # 엔진 tasks + reload watcher + sync + backfill + reconcile + selector 동시 실행
        all_tasks = self._tasks + [reload_task, sync_task, backfill_task, reconcile_task, selector_task]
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

    async def _run_representative_selector(
        self,
        capital_manager,
    ) -> None:
        """15:19/16:10에 그룹별 대표 선정 실행 + 재시작 catchup."""
        from app.common.database import async_session_factory
        from app.common.market.timezone import now_kst

        db = async_session_factory()
        self._engine_sessions.append(db)
        selector = EntryRepresentativeSelector(db=db, allocations=capital_manager._allocations)

        await self._catchup_selection(selector)

        last_group1_date = ""
        last_group2_date = ""
        while True:
            try:
                now = now_kst()
                today = now.strftime("%Y%m%d")
                hhmm = now.hour * 100 + now.minute

                if hhmm == 1519 and last_group1_date != today:
                    if not await selector.already_selected(GROUP_1, today):
                        count = await selector.select_for_group(GROUP_1, today)
                        logger.info("그룹1 대표 선정 완료", count=count, date=today)
                    last_group1_date = today

                if hhmm == 1610 and last_group2_date != today:
                    if not await selector.already_selected(GROUP_2, today):
                        count = await selector.select_for_group(GROUP_2, today)
                        logger.info("그룹2 대표 선정 완료", count=count, date=today)
                    last_group2_date = today
            except asyncio.CancelledError:
                return
            except Exception as e:
                logger.error("대표 선정 배치 오류", error=str(e))
            await asyncio.sleep(30)

    async def _catchup_selection(self, selector: EntryRepresentativeSelector) -> None:
        """재시작 시 놓친 배치 보정."""
        from app.common.market.timezone import now_kst

        now = now_kst()
        today = now.strftime("%Y%m%d")
        hhmm = now.hour * 100 + now.minute

        try:
            if 1519 <= hhmm <= 1530:
                if not await selector.already_selected(GROUP_1, today):
                    count = await selector.select_for_group(GROUP_1, today)
                    logger.warning(
                        "catchup 그룹1 대표 선정",
                        count=count,
                        hhmm=hhmm,
                    )
            if 1610 <= hhmm <= 2359:
                if not await selector.already_selected(GROUP_2, today):
                    count = await selector.select_for_group(GROUP_2, today)
                    logger.warning(
                        "catchup 그룹2 대표 선정",
                        count=count,
                        hhmm=hhmm,
                    )
        except Exception as e:
            logger.error("catchup 대표 선정 오류", error=str(e))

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

    async def _find_recent_strategy_type(self, stock_code: str, trading_mode: str) -> str | None:
        """최근 체결 이력으로 전략 타입을 추정.

        정규화 이전에 저장된 trade 레코드(예: Q530107)도 매칭하기 위해
        원본 코드와 정규화된 코드 양쪽으로 검색한다.
        """
        from sqlalchemy import select

        from app.domains.trade.models import Trade

        normalized_code = normalize_stock_code(stock_code)
        code_candidates = {stock_code.strip(), normalized_code}
        recent_trade = (
            await self._db.execute(
                select(Trade)
                .where(
                    Trade.stock_code.in_(code_candidates),
                    Trade.status.in_(["filled", "simulated"]),
                    Trade.strategy_type.isnot(None),
                    Trade.trading_mode == trading_mode,
                )
                .order_by(Trade.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        return recent_trade.strategy_type if recent_trade else None

    async def _sync_holdings_with_kis(self, kis_stock: KisDomesticStock, is_mock: bool = False) -> int:
        """KIS 잔고와 DB Holding 동기화. 변경 건수 반환."""
        from sqlalchemy import select

        from app.domains.portfolio.models import Holding
        from app.domains.trade.models import Trade

        balance = await kis_stock.get_balance()
        kis_map = {normalize_stock_code(item.stock_code): item for item in balance.items}
        trading_mode = "mock" if is_mock else "real"
        all_holdings = (
            (await self._db.execute(select(Holding).where(Holding.trading_mode == trading_mode))).scalars().all()
        )
        db_map: dict[str, list[Holding]] = {}
        for holding in all_holdings:
            db_map.setdefault(normalize_stock_code(holding.stock_code), []).append(holding)
        changed = 0

        # DB에만 있고 KIS에 없음 → 삭제
        # 모의투자 장중에만 "당일 매수" 보호 (장외 시간에는 KIS를 source of truth로 신뢰)
        from datetime import datetime, timezone

        from app.common.market.timezone import now_kst as _now_kst

        today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        now_kst = _now_kst()
        now_min = now_kst.hour * 60 + now_kst.minute
        is_during_market = 9 * 60 <= now_min <= 16 * 60  # 09:00~16:00 (장 마감 후 정산 버퍼 포함)
        for code, holdings in db_map.items():
            if code not in kis_map:
                for h in holdings:
                    code_variants = {code, h.stock_code}
                    # 모의투자 + 장중: 당일 전략별 순 매수 수량이 양수면 보호 (부분 매도 고려)
                    # 장외 시간에는 KIS 잔고를 신뢰하고 유령 삭제
                    if is_mock and is_during_market:
                        from sqlalchemy import func as _func

                        buy_qty = (
                            await self._db.execute(
                                select(_func.coalesce(_func.sum(Trade.quantity), 0)).where(
                                    Trade.stock_code.in_(code_variants),
                                    Trade.side == "buy",
                                    Trade.status.in_(["filled", "simulated"]),
                                    Trade.created_at >= today_start,
                                    Trade.trading_mode == trading_mode,
                                    Trade.strategy_type == h.strategy_type,
                                )
                            )
                        ).scalar() or 0
                        sell_qty = (
                            await self._db.execute(
                                select(_func.coalesce(_func.sum(Trade.quantity), 0)).where(
                                    Trade.stock_code.in_(code_variants),
                                    Trade.side == "sell",
                                    Trade.status.in_(["filled", "simulated"]),
                                    Trade.created_at >= today_start,
                                    Trade.trading_mode == trading_mode,
                                    Trade.strategy_type == h.strategy_type,
                                )
                            )
                        ).scalar() or 0
                        if buy_qty > sell_qty:
                            logger.info(
                                "KIS 동기화: 장중 당일 전략별 잔여 수량 보호",
                                stock_code=code,
                                strategy_type=h.strategy_type,
                                net_qty=buy_qty - sell_qty,
                            )
                            continue
                    await self._db.delete(h)
                    changed += 1
                    logger.warning("KIS 동기화: 유령 holding 삭제", stock_code=code, strategy_type=h.strategy_type)

        # KIS에 있는 종목 → 수량/가격 보정 또는 신규 추가
        for code, item in kis_map.items():
            # 가능수량 0 = 이미 전량 매도됨 (결제 미완료 상태) → DB holding 삭제
            # 단, 당일 순매수가 양수인 종목은 정산 지연일 수 있으므로 보호
            if item.sellable_quantity <= 0 and item.quantity > 0:
                holdings_for_code = db_map.get(code, [])
                for h in holdings_for_code:
                    if is_mock:
                        from sqlalchemy import func as _func2

                        code_variants = {code, h.stock_code}
                        net_buy = (
                            await self._db.execute(
                                select(
                                    _func2.coalesce(
                                        _func2.sum(
                                            _func2.case(
                                                (Trade.side == "buy", Trade.quantity),
                                                else_=-Trade.quantity,
                                            )
                                        ),
                                        0,
                                    )
                                ).where(
                                    Trade.stock_code.in_(code_variants),
                                    Trade.status.in_(["filled", "simulated"]),
                                    Trade.created_at >= today_start,
                                    Trade.trading_mode == trading_mode,
                                    Trade.strategy_type == h.strategy_type,
                                )
                            )
                        ).scalar() or 0
                        if net_buy > 0:
                            logger.info(
                                "KIS 동기화: 당일 순매수 종목 보호 (가능수량=0, 정산 지연)",
                                stock_code=code,
                                strategy_type=h.strategy_type,
                                net_buy=net_buy,
                            )
                            continue
                    await self._db.delete(h)
                    changed += 1
                    logger.info(
                        "KIS 동기화: 매도 완료 종목 정리 (가능수량=0)",
                        stock_code=code,
                        hldg_qty=item.quantity,
                        strategy_type=h.strategy_type,
                    )
                continue

            holdings = db_map.get(code, [])
            if holdings:
                if len(holdings) == 1:
                    # 단일 전략 보유 종목은 KIS 잔고를 그대로 반영한다.
                    h = holdings[0]
                    if h.quantity != item.quantity or h.average_buy_price != item.average_price:
                        h.quantity = item.quantity
                        h.average_buy_price = item.average_price
                        h.stock_name = item.stock_name or h.stock_name
                        changed += 1
                    # 전략이 미확정인 경우에만 최근 체결 이력으로 보정한다.
                    recent_strategy = await self._find_recent_strategy_type(code, trading_mode)
                    if recent_strategy and h.strategy_type == "unknown":
                        logger.info(
                            "KIS 동기화: unknown strategy_type 보정",
                            stock_code=code,
                            old=h.strategy_type,
                            new=recent_strategy,
                        )
                        h.strategy_type = recent_strategy
                        changed += 1
                else:
                    # 같은 종목을 여러 전략이 보유 중이면 KIS 총잔고를 특정 전략에 덮어쓰면 안 된다.
                    # 다만 KIS 총수량과 일부 전략 holding 조합이 정확히 일치하면 나머지는 stale holding으로 정리한다.
                    total_db_quantity = sum(h.quantity for h in holdings)
                    holdings_to_keep = holdings
                    if total_db_quantity != item.quantity:
                        exact_subset = _find_exact_quantity_subset(holdings, item.quantity)
                        if exact_subset is not None:
                            keep_ids = {id(h) for h in exact_subset}
                            for h in holdings:
                                if id(h) not in keep_ids:
                                    await self._db.delete(h)
                                    changed += 1
                                    logger.warning(
                                        "KIS 동기화: 복수 전략 stale holding 삭제",
                                        stock_code=code,
                                        strategy_type=h.strategy_type,
                                        quantity=h.quantity,
                                        kis_quantity=item.quantity,
                                    )
                            holdings_to_keep = exact_subset

                    for h in holdings_to_keep:
                        if item.stock_name and h.stock_name != item.stock_name:
                            h.stock_name = item.stock_name
                            changed += 1
                    if total_db_quantity != item.quantity and holdings_to_keep is holdings:
                        logger.warning(
                            "KIS 동기화: 복수 전략 보유 수량 불일치 — 전략별 holding 보존",
                            stock_code=code,
                            kis_quantity=item.quantity,
                            db_quantity=total_db_quantity,
                            strategies={h.strategy_type: h.quantity for h in holdings},
                        )
            else:
                # KIS 잔고가 실제로 남아 있으면 최근 매도 이력이 있어도 Holding을 복구한다.
                # 부분 매도 직후 DB holding이 사라진 경우 recent_sell만으로 복구를 막으면
                # 잔여 물량이 unmanaged 상태가 되어 손절/익절이 영구히 멈출 수 있다.
                # KIS를 source of truth로 보고 현재 잔고를 우선 반영한다.
                strategy = await self._find_recent_strategy_type(code, trading_mode) or "unknown"
                self._db.add(
                    Holding(
                        stock_code=code,
                        stock_name=item.stock_name,
                        strategy_type=strategy,
                        quantity=item.quantity,
                        average_buy_price=item.average_price,
                        trading_mode=trading_mode,
                    )
                )
                changed += 1
                logger.info("KIS 동기화: holding 추가", stock_code=code, strategy=strategy)

        if changed:
            await self._db.commit()
        return changed

    async def _liquidate_inactive_holdings(
        self,
        kis_stock: KisDomesticStock,
        active_types: set[str],
    ) -> None:
        """비활성 전략의 보유 종목을 자동 청산.

        전략을 끄면 해당 전략의 엔진이 시작되지 않아 청산 로직이 작동하지 않음.
        엔진 시작 전에 비활성 전략의 holding을 시장가 매도.
        """
        from sqlalchemy import select

        from app.domains.portfolio.models import Holding
        from app.worker.trading.executor.base_executor import BaseOrderExecutor

        try:
            mode = await get_trading_mode(self._redis)
            all_holdings = (await self._db.execute(select(Holding).where(Holding.trading_mode == mode))).scalars().all()
            inactive_holdings = []
            for h in all_holdings:
                if h.strategy_type == "unknown":
                    logger.warning(
                        "전략 미확정 holding은 자동 청산 제외",
                        stock_code=h.stock_code,
                        quantity=h.quantity,
                    )
                    continue
                if h.strategy_type not in active_types:
                    inactive_holdings.append(h)

            if not inactive_holdings:
                return

            executor = BaseOrderExecutor(kis_stock, self._db)
            for h in inactive_holdings:
                logger.warning(
                    "비활성 전략 보유종목 청산",
                    stock_code=h.stock_code,
                    strategy_type=h.strategy_type,
                    quantity=h.quantity,
                )
                try:
                    trade = await executor.execute_order(
                        h.strategy_type,
                        h.stock_code,
                        h.stock_name,
                        "sell",
                        h.quantity,
                        0,
                        estimated_price=h.average_buy_price,
                        trading_mode=mode,
                    )
                    if trade.status in ("filled", "simulated", "rejected"):
                        await self._db.delete(h)
                        await self._db.commit()
                        logger.info("비활성 전략 청산 완료", stock_code=h.stock_code)
                except Exception as e:
                    logger.error("비활성 전략 청산 실패", stock_code=h.stock_code, error=str(e))
        except Exception as e:
            logger.error("비활성 전략 청산 전체 실패", error=str(e))

    async def _global_holding_sync(self, kis_stock: KisDomesticStock, is_mock: bool = False) -> None:
        """엔진 시작 시 전체 holding을 KIS 잔고와 동기화."""
        try:
            changed = await self._sync_holdings_with_kis(kis_stock, is_mock=is_mock)
            logger.info("글로벌 잔고 동기화 완료", changed=changed)
        except Exception as e:
            logger.error("글로벌 잔고 동기화 실패 (무시)", error=str(e))

    async def _periodic_kis_sync(self, kis_stock: KisDomesticStock, is_mock: bool = False) -> None:
        """장중 주기적으로 KIS 잔고와 DB Holding을 동기화.

        장외 시간에는 다음 장 시작까지 한 번에 sleep하여 불필요한 API 호출을 방지한다.
        """
        from app.worker.trading.defaults import KIS_SYNC_INTERVAL_SEC

        while True:
            if not self._is_engine_active_hours():
                wait_sec = self._seconds_until_engine_active()
                logger.info("KIS 동기화: 장외 시간, 대기", wait_minutes=round(wait_sec / 60))
                await asyncio.sleep(wait_sec)
                continue
            await asyncio.sleep(KIS_SYNC_INTERVAL_SEC)
            try:
                changed = await self._sync_holdings_with_kis(kis_stock, is_mock=is_mock)
                if changed:
                    logger.info("KIS 주기 동기화 완료", changed=changed)
            except asyncio.CancelledError:
                return
            except Exception as e:
                logger.debug("KIS 주기 동기화 실패", error=str(e))

    async def _periodic_price_backfill(self) -> None:
        """5분마다 scan_detail의 price_after_5m/10m을 백필.

        장외 시간에는 다음 장 시작까지 한 번에 sleep.
        """
        from app.worker.trading.price_backfill import backfill_prices

        while True:
            if not self._is_engine_active_hours():
                wait_sec = self._seconds_until_engine_active()
                await asyncio.sleep(wait_sec)
                continue
            await asyncio.sleep(300)  # 5분
            try:
                updated = await backfill_prices(self._db, batch_size=50)
                if updated:
                    logger.info("가격 백필 완료", updated=updated)
            except asyncio.CancelledError:
                return
            except Exception as e:
                logger.debug("가격 백필 실패", error=str(e))

    async def _periodic_trade_reconciliation(self, kis_stock: KisDomesticStock, *, is_mock: bool = False) -> None:
        """장중 60초마다 KIS 체결 내역으로 DB Trade 가격/수량 보정."""
        from app.worker.trading.trade_reconciler import reconcile_today_trades

        while True:
            if not self._is_engine_active_hours():
                wait_sec = self._seconds_until_engine_active()
                logger.info("체결가 보정: 장외 시간, 대기", wait_minutes=round(wait_sec / 60))
                await asyncio.sleep(wait_sec)
                continue
            await asyncio.sleep(60)
            try:
                mode = await get_trading_mode(self._redis)
                updated = await reconcile_today_trades(self._db, kis_stock, mode)
                if updated:
                    logger.info("체결가 보정 완료", updated=updated)
            except asyncio.CancelledError:
                return
            except Exception as e:
                logger.debug("체결가 보정 실패", error=str(e))

    @staticmethod
    def _is_engine_active_hours() -> bool:
        """엔진 인프라(KIS 동기화, 백필)가 활성화되어야 하는 시간인지 확인.

        PRE_MARKET(08:30) ~ MARKET_CLOSE+60분(16:30) 범위.
        새 전략이 추가되어 시간대가 달라지면 상수만 조정하면 된다.
        """
        from app.common.market.timezone import now_kst as _now_kst
        from app.external.kis.constants import (
            MARKET_CLOSE_HOUR,
            MARKET_CLOSE_MINUTE,
            PRE_MARKET_HOUR,
            PRE_MARKET_MINUTE,
        )

        now = _now_kst()
        t = now.hour * 60 + now.minute
        start = PRE_MARKET_HOUR * 60 + PRE_MARKET_MINUTE  # 08:30
        end = MARKET_CLOSE_HOUR * 60 + MARKET_CLOSE_MINUTE + 60  # 16:30
        return start <= t <= end

    @staticmethod
    def _seconds_until_engine_active() -> int:
        """다음 엔진 활성 시간(PRE_MARKET)까지 남은 초를 계산한다."""
        from datetime import timedelta

        from app.common.market.timezone import now_kst as _now_kst
        from app.external.kis.constants import PRE_MARKET_HOUR, PRE_MARKET_MINUTE

        now = _now_kst()
        target = now.replace(hour=PRE_MARKET_HOUR, minute=PRE_MARKET_MINUTE, second=0, microsecond=0)
        if now >= target:
            target += timedelta(days=1)
        delta = int((target - now).total_seconds())
        return max(60, min(delta, 86400))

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
            if hasattr(engine, "stop"):
                await engine.stop()
        except Exception as e:
            logger.error("전략 엔진 비정상 종료", strategy_type=strategy_type, error=str(e))

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
