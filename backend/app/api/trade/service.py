"""매매 이력 비즈니스 로직"""

from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.exception import TradeNotFoundError
from app.api.trade.model import Trade
from app.api.trade.repository import TradeRepository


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
