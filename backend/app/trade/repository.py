"""매매 이력 DB 접근"""

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.trade.model import Trade


class TradeRepository:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def find_paginated(
        self, page: int = 1, per_page: int = 20,
        from_dt: datetime | None = None, to_dt: datetime | None = None,
    ) -> tuple[list[Trade], int]:
        query = select(Trade).order_by(Trade.created_at.desc())
        count_query = select(func.count()).select_from(Trade)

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

    async def get_stats(self) -> dict:
        total = (await self._db.execute(select(func.count()).select_from(Trade).where(Trade.status == "filled"))).scalar() or 0
        return {"total_trades": total}
