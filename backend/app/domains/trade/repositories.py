"""매매 이력 DB 접근"""

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.market.timezone import KST
from app.common.utils.strategy_filter import apply_strategy_filter, strategy_type_condition
from app.domains.trade.models import Trade
from app.worker.trading.core.defaults import EXECUTED_TRADE_STATUSES

_EXEC_STATUSES = list(EXECUTED_TRADE_STATUSES)  # SQL in_() 용 list 캐싱


class TradeRepository:
    def __init__(self, db: AsyncSession, trading_mode: str = "mock") -> None:
        self._db = db
        self._trading_mode = trading_mode

    async def find_paginated(
        self,
        page: int = 1,
        per_page: int = 20,
        from_dt: datetime | None = None,
        to_dt: datetime | None = None,
        stock_code: str | None = None,
        strategy_type: str | None = None,
    ) -> tuple[list[Trade], int]:
        # 체결 완료(filled/simulated)만 조회 — rejected/pending은 실제 거래가 아니므로 제외
        base_cond = (
            Trade.trading_mode == self._trading_mode,
            Trade.status.in_(_EXEC_STATUSES),
        )
        query = select(Trade).where(*base_cond).order_by(Trade.created_at.desc())
        count_query = select(func.count()).select_from(Trade).where(*base_cond)

        if stock_code:
            query = query.where(Trade.stock_code == stock_code)
            count_query = count_query.where(Trade.stock_code == stock_code)
        query = apply_strategy_filter(query, Trade.strategy_type, strategy_type)
        count_query = apply_strategy_filter(count_query, Trade.strategy_type, strategy_type)
        if from_dt:
            query = query.where(Trade.created_at >= from_dt)
            count_query = count_query.where(Trade.created_at >= from_dt)
        if to_dt:
            query = query.where(Trade.created_at < to_dt)
            count_query = count_query.where(Trade.created_at < to_dt)

        total = (await self._db.execute(count_query)).scalar() or 0
        query = query.offset((page - 1) * per_page).limit(per_page)
        result = await self._db.execute(query)
        return list(result.scalars().all()), total

    async def find_by_id(self, trade_id: str) -> Trade | None:
        result = await self._db.execute(
            select(Trade).where(Trade.id == trade_id, Trade.trading_mode == self._trading_mode)
        )
        return result.scalar_one_or_none()

    async def get_filled_trades_by_stock_codes(self, stock_codes: set[str]) -> list[Trade]:
        """종목 집합의 전체 체결 거래 — FIFO 손익 매칭용 (시계열 매수/매도 전체 필요)."""
        if not stock_codes:
            return []
        result = await self._db.execute(
            select(Trade).where(
                Trade.status.in_(_EXEC_STATUSES),
                Trade.trading_mode == self._trading_mode,
                Trade.stock_code.in_(stock_codes),
            )
        )
        return list(result.scalars().all())

    async def get_filled_trades_by_period(
        self,
        period_filter=None,
        side: str | None = None,
        strategy_type: str | None = None,
    ) -> list[Trade]:
        """기간/side 조건에 맞는 체결 거래 목록 반환"""
        filters = [Trade.status.in_(_EXEC_STATUSES), Trade.trading_mode == self._trading_mode]
        if period_filter is not None:
            filters.append(period_filter)
        if side:
            filters.append(Trade.side == side)
        cond = strategy_type_condition(Trade.strategy_type, strategy_type)
        if cond is not None:
            filters.append(cond)
        result = await self._db.execute(select(Trade).where(*filters))
        return list(result.scalars().all())

    async def get_filled_count_by_period(self, period_filter=None, strategy_type: str | None = None) -> int:
        """기간 조건에 맞는 체결 거래 수"""
        filters = [Trade.status.in_(_EXEC_STATUSES), Trade.trading_mode == self._trading_mode]
        if period_filter is not None:
            filters.append(period_filter)
        cond = strategy_type_condition(Trade.strategy_type, strategy_type)
        if cond is not None:
            filters.append(cond)
        result = await self._db.execute(select(func.count()).select_from(Trade).where(*filters))
        return result.scalar() or 0

    async def get_buy_avg_prices(self, strategy_type: str | None = None) -> dict[str, float]:
        """종목별 buy 가중평균가 (수량 가중)"""
        filters = [
            Trade.status.in_(_EXEC_STATUSES),
            Trade.side == "buy",
            Trade.trading_mode == self._trading_mode,
        ]
        cond = strategy_type_condition(Trade.strategy_type, strategy_type)
        if cond is not None:
            filters.append(cond)
        result = await self._db.execute(
            select(
                Trade.stock_code,
                (func.sum(Trade.price * Trade.quantity) / func.sum(Trade.quantity)).label("avg_buy_price"),
            )
            .where(*filters)
            .group_by(Trade.stock_code)
        )
        return {row.stock_code: float(row.avg_buy_price) for row in result.all()}

    async def get_sell_avg_prices(self, strategy_type: str | None = None) -> dict[str, float]:
        """종목별 sell 가중평균가 (수량 가중)"""
        filters = [
            Trade.status.in_(_EXEC_STATUSES),
            Trade.side == "sell",
            Trade.trading_mode == self._trading_mode,
        ]
        cond = strategy_type_condition(Trade.strategy_type, strategy_type)
        if cond is not None:
            filters.append(cond)
        result = await self._db.execute(
            select(
                Trade.stock_code,
                (func.sum(Trade.price * Trade.quantity) / func.sum(Trade.quantity)).label("avg_sell_price"),
            )
            .where(*filters)
            .group_by(Trade.stock_code)
        )
        return {row.stock_code: float(row.avg_sell_price) for row in result.all()}

    async def get_today_filled_count(self, strategy_type: str | None = None) -> int:
        """오늘 체결 수"""
        today_start = self._today_start_utc()
        filters = [
            Trade.status.in_(_EXEC_STATUSES),
            Trade.created_at >= today_start,
            Trade.trading_mode == self._trading_mode,
        ]
        cond = strategy_type_condition(Trade.strategy_type, strategy_type)
        if cond is not None:
            filters.append(cond)
        result = await self._db.execute(select(func.count()).select_from(Trade).where(*filters))
        return result.scalar() or 0

    async def get_today_sell_trades(self, strategy_type: str | None = None) -> list[Trade]:
        """오늘 체결된 sell 거래 목록"""
        today_start = self._today_start_utc()
        filters = [
            Trade.status.in_(_EXEC_STATUSES),
            Trade.side == "sell",
            Trade.created_at >= today_start,
            Trade.trading_mode == self._trading_mode,
        ]
        cond = strategy_type_condition(Trade.strategy_type, strategy_type)
        if cond is not None:
            filters.append(cond)
        result = await self._db.execute(select(Trade).where(*filters))
        return list(result.scalars().all())

    async def get_ai_buy_trades(self) -> list[Trade]:
        """AI 판단이 있는 체결된 buy 거래"""
        result = await self._db.execute(
            select(Trade).where(
                Trade.status.in_(_EXEC_STATUSES),
                Trade.side == "buy",
                Trade.ai_decision_id.isnot(None),
                Trade.trading_mode == self._trading_mode,
            )
        )
        return list(result.scalars().all())

    async def get_daily_trades(self, days: int = 30, strategy_type: str | None = None) -> list[Trade]:
        """최근 N일간 체결 거래 목록"""
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        filters = [
            Trade.status.in_(_EXEC_STATUSES),
            Trade.created_at >= cutoff,
            Trade.trading_mode == self._trading_mode,
        ]
        cond = strategy_type_condition(Trade.strategy_type, strategy_type)
        if cond is not None:
            filters.append(cond)
        result = await self._db.execute(select(Trade).where(*filters).order_by(Trade.created_at))
        return list(result.scalars().all())

    @staticmethod
    def build_date_filter(from_dt: datetime | None, to_dt: datetime | None):
        """날짜 범위 필터. from/to 모두 None이면 None (전체)."""
        conditions = []
        if from_dt:
            conditions.append(Trade.created_at >= from_dt)
        if to_dt:
            conditions.append(Trade.created_at < to_dt)  # 상한 exclusive (kst_date_range_to_utc 와 정합)
        if not conditions:
            return None
        from sqlalchemy import and_

        return and_(*conditions) if len(conditions) > 1 else conditions[0]

    @staticmethod
    def build_period_filter(period: str):
        """기간 필터 조건을 반환한다. 'all'이면 None."""
        now = datetime.now(KST)
        if period == "today":
            start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        elif period == "week":
            start = (now - timedelta(days=7)).replace(
                hour=0,
                minute=0,
                second=0,
                microsecond=0,
            )
        elif period == "month":
            start = (now - timedelta(days=30)).replace(
                hour=0,
                minute=0,
                second=0,
                microsecond=0,
            )
        else:
            return None
        start = start.astimezone(timezone.utc)
        return Trade.created_at >= start

    @staticmethod
    def _today_start_utc() -> datetime:
        now = datetime.now(KST)
        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        return today_start.astimezone(timezone.utc)
