"""매매 이력 비즈니스 로직"""

from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.api.trade.model import Trade
from app.api.trade.repository import TradeRepository
from app.common.exception import TradeNotFoundError


class TradeService:
    def __init__(self, db: AsyncSession) -> None:
        self._repo = TradeRepository(db)

    async def get_paginated(
        self, page: int = 1, per_page: int = 20,
        from_dt: datetime | None = None, to_dt: datetime | None = None,
    ) -> tuple[list[Trade], int]:
        return await self._repo.find_paginated(page, per_page, from_dt, to_dt)

    async def get_by_id(self, trade_id: str) -> Trade:
        trade = await self._repo.find_by_id(trade_id)
        if not trade:
            raise TradeNotFoundError()
        return trade

    async def get_stats(self, period: str = "all") -> dict:
        return await self._repo.get_stats(period)

    async def get_daily_pnl(self, days: int = 30) -> list[dict]:
        return await self._repo.get_daily_pnl(days)

    async def get_stats_by_stock(self) -> list[dict]:
        return await self._repo.get_stats_by_stock()
