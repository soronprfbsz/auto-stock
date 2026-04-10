from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.portfolio.models import Holding


class PortfolioRepository:
    def __init__(self, db: AsyncSession, trading_mode: str = "mock") -> None:
        self._db = db
        self._trading_mode = trading_mode

    async def find_all(self) -> list[Holding]:
        result = await self._db.execute(
            select(Holding).where(Holding.trading_mode == self._trading_mode).order_by(Holding.stock_code)
        )
        return list(result.scalars().all())
