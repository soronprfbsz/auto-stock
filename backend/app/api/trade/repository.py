"""매매 이력 DB 접근"""

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.trade.model import Trade


class TradeRepository:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def find_paginated(
        self, page: int = 1, per_page: int = 20,
        from_dt: datetime | None = None, to_dt: datetime | None = None,
        stock_code: str | None = None,
    ) -> tuple[list[Trade], int]:
        query = select(Trade).order_by(Trade.created_at.desc())
        count_query = select(func.count()).select_from(Trade)

        if stock_code:
            query = query.where(Trade.stock_code == stock_code)
            count_query = count_query.where(Trade.stock_code == stock_code)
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
        result = await self._db.execute(select(Trade).where(Trade.id == trade_id))
        return result.scalar_one_or_none()

    async def get_filled_trades_by_period(
        self, period_filter=None, side: str | None = None,
    ) -> list[Trade]:
        """기간/side 조건에 맞는 체결 거래 목록 반환"""
        filters = [Trade.status == "filled"]
        if period_filter is not None:
            filters.append(period_filter)
        if side:
            filters.append(Trade.side == side)
        result = await self._db.execute(select(Trade).where(*filters))
        return list(result.scalars().all())

    async def get_filled_count_by_period(self, period_filter=None) -> int:
        """기간 조건에 맞는 체결 거래 수"""
        filters = [Trade.status == "filled"]
        if period_filter is not None:
            filters.append(period_filter)
        result = await self._db.execute(
            select(func.count()).select_from(Trade).where(*filters)
        )
        return result.scalar() or 0

    async def get_buy_avg_prices(self) -> dict[str, float]:
        """종목별 buy 가중평균가 (수량 가중)"""
        result = await self._db.execute(
            select(
                Trade.stock_code,
                (func.sum(Trade.price * Trade.quantity) / func.sum(Trade.quantity)).label("avg_buy_price"),
            )
            .where(Trade.status.in_(["filled", "simulated"]), Trade.side == "buy")
            .group_by(Trade.stock_code)
        )
        return {row.stock_code: float(row.avg_buy_price) for row in result.all()}

    async def get_sell_avg_prices(self) -> dict[str, float]:
        """종목별 sell 가중평균가 (수량 가중)"""
        result = await self._db.execute(
            select(
                Trade.stock_code,
                (func.sum(Trade.price * Trade.quantity) / func.sum(Trade.quantity)).label("avg_sell_price"),
            )
            .where(Trade.status.in_(["filled", "simulated"]), Trade.side == "sell")
            .group_by(Trade.stock_code)
        )
        return {row.stock_code: float(row.avg_sell_price) for row in result.all()}

    async def get_today_filled_count(self) -> int:
        """오늘 체결 수"""
        today_start = datetime.now(timezone.utc).replace(
            hour=0, minute=0, second=0, microsecond=0,
        )
        result = await self._db.execute(
            select(func.count())
            .select_from(Trade)
            .where(Trade.status == "filled", Trade.created_at >= today_start)
        )
        return result.scalar() or 0

    async def get_today_sell_trades(self) -> list[Trade]:
        """오늘 체결된 sell 거래 목록"""
        today_start = datetime.now(timezone.utc).replace(
            hour=0, minute=0, second=0, microsecond=0,
        )
        result = await self._db.execute(
            select(Trade).where(
                Trade.status == "filled",
                Trade.side == "sell",
                Trade.created_at >= today_start,
            )
        )
        return list(result.scalars().all())

    async def get_ai_buy_trades(self) -> list[Trade]:
        """AI 판단이 있는 체결된 buy 거래"""
        result = await self._db.execute(
            select(Trade).where(
                Trade.status == "filled",
                Trade.side == "buy",
                Trade.ai_decision_id.isnot(None),
            )
        )
        return list(result.scalars().all())

    async def get_daily_trades(self, days: int = 30) -> list[Trade]:
        """최근 N일간 체결 거래 목록"""
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        result = await self._db.execute(
            select(Trade)
            .where(Trade.status == "filled", Trade.created_at >= cutoff)
            .order_by(Trade.created_at)
        )
        return list(result.scalars().all())

    @staticmethod
    def build_period_filter(period: str):
        """기간 필터 조건을 반환한다. 'all'이면 None."""
        now = datetime.now(timezone.utc)
        if period == "today":
            start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        elif period == "week":
            start = (now - timedelta(days=7)).replace(
                hour=0, minute=0, second=0, microsecond=0,
            )
        elif period == "month":
            start = (now - timedelta(days=30)).replace(
                hour=0, minute=0, second=0, microsecond=0,
            )
        else:
            return None
        return Trade.created_at >= start
