from sqlalchemy.ext.asyncio import AsyncSession

from app.portfolio.model import Holding
from app.portfolio.repository import PortfolioRepository


class PortfolioService:
    def __init__(self, db: AsyncSession) -> None:
        self._repo = PortfolioRepository(db)

    async def get_all(self) -> list[Holding]:
        return await self._repo.find_all()
