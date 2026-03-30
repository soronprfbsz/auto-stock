from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.portfolio.model import Holding
from app.api.stock.model import WatchedStock


class PortfolioRepository:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def find_all(self) -> list[Holding]:
        result = await self._db.execute(select(Holding).order_by(Holding.stock_code))
        return list(result.scalars().all())

    async def get_stock_name_map(self) -> dict[str, str]:
        result = await self._db.execute(
            select(WatchedStock.stock_code, WatchedStock.stock_name)
        )
        return {r.stock_code: r.stock_name for r in result.all()}
