"""KIS ↔ DB holding 동기화 + 비활성 전략 청산 컴포넌트.

multi_engine.py에서 분리. 비즈니스 로직은 그대로 유지하며,
DB 세션과 Redis 클라이언트는 생성자 주입으로 받는다.
"""

from __future__ import annotations

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.stock.code import normalize_stock_code
from app.external.kis.domestic_stock import KisDomesticStock

logger = structlog.get_logger()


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


class HoldingSync:
    """KIS 잔고와 DB Holding을 동기화하고 비활성 전략 보유를 청산한다."""

    def __init__(self, db: AsyncSession, redis_client) -> None:
        self._db = db
        self._redis = redis_client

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
                    Trade.status.in_(["filled", "simulated", "unconfirmed"]),
                    Trade.strategy_type.isnot(None),
                    Trade.trading_mode == trading_mode,
                )
                .order_by(Trade.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        return recent_trade.strategy_type if recent_trade else None

    async def sync_with_kis(self, kis_stock: KisDomesticStock, is_mock: bool = False) -> int:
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
        # 장중에는 모의/실전 모두 "당일 매수" 보호 (KIS 잔고 반영 지연 방지).
        # 실전도 매수 주문 직후 KIS balance에 반영되기까지 수 초 지연이 있어
        # 그 사이 sync 주기가 돌면 유령 holding으로 잘못 판정돼 삭제될 수 있다.
        # 장외 시간에는 KIS를 source of truth로 신뢰하고 유령 정리.
        from datetime import datetime, timezone

        from app.common.market.timezone import now_kst as _now_kst

        today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        now_kst = _now_kst()
        now_min = now_kst.hour * 60 + now_kst.minute
        is_during_market = 9 * 60 <= now_min <= 18 * 60  # 09:00~18:00 (동시호가 매수 정산 지연 보호)
        for code, holdings in db_map.items():
            if code not in kis_map:
                for h in holdings:
                    code_variants = {code, h.stock_code}
                    # 장중: 당일 전략별 순 매수 수량이 양수면 보호 (부분 매도 고려).
                    # 장외 시간에는 KIS 잔고를 신뢰하고 유령 삭제.
                    if is_during_market:
                        from sqlalchemy import func as _func

                        buy_qty = (
                            await self._db.execute(
                                select(_func.coalesce(_func.sum(Trade.quantity), 0)).where(
                                    Trade.stock_code.in_(code_variants),
                                    Trade.side == "buy",
                                    Trade.status.in_(["filled", "simulated", "unconfirmed"]),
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
                                    Trade.status.in_(["filled", "simulated", "unconfirmed"]),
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
                    # 모의/실전 모두: 당일 순매수가 양수면 "정산 지연" 간주하고 보호.
                    # (T+0 결제 계좌 외 일부 종목은 당일 재매도 불가로 sellable=0이 될 수 있음)
                    from sqlalchemy import case as _case
                    from sqlalchemy import func as _func2

                    code_variants = {code, h.stock_code}
                    net_buy = (
                        await self._db.execute(
                            select(
                                _func2.coalesce(
                                    _func2.sum(
                                        _case(
                                            (Trade.side == "buy", Trade.quantity),
                                            else_=-Trade.quantity,
                                        )
                                    ),
                                    0,
                                )
                            ).where(
                                Trade.stock_code.in_(code_variants),
                                Trade.status.in_(["filled", "simulated", "unconfirmed"]),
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

    async def global_sync(self, kis_stock: KisDomesticStock, is_mock: bool = False) -> None:
        """엔진 시작 시 전체 holding을 KIS 잔고와 동기화."""
        try:
            changed = await self.sync_with_kis(kis_stock, is_mock=is_mock)
            logger.info("글로벌 잔고 동기화 완료", changed=changed)
        except Exception as e:
            logger.error("글로벌 잔고 동기화 실패 (무시)", error=str(e))

    async def liquidate_inactive(
        self,
        kis_stock: KisDomesticStock,
        active_types: set[str],
        mode: str,
    ) -> None:
        """비활성 전략의 보유 종목을 자동 청산.

        전략을 끄면 해당 전략의 엔진이 시작되지 않아 청산 로직이 작동하지 않음.
        엔진 시작 전에 비활성 전략의 holding을 시장가 매도.
        """
        from sqlalchemy import select

        from app.domains.portfolio.models import Holding
        from app.worker.trading.executor.base_executor import BaseOrderExecutor

        try:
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
