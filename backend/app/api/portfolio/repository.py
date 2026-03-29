from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.portfolio.model import Holding


class PortfolioRepository:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def find_all(self) -> list[Holding]:
        result = await self._db.execute(select(Holding).order_by(Holding.stock_name))
        return list(result.scalars().all())
