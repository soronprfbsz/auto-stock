"""감시 종목 DB 접근"""

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.stock.models import WatchedStock


class StockRepository:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def find_all(self) -> list[WatchedStock]:
        result = await self._db.execute(select(WatchedStock).order_by(WatchedStock.created_at.desc()))
        return list(result.scalars().all())

    async def find_by_code(self, stock_code: str) -> WatchedStock | None:
        result = await self._db.execute(select(WatchedStock).where(WatchedStock.stock_code == stock_code))
        return result.scalar_one_or_none()

    async def create(self, stock: WatchedStock) -> WatchedStock:
        self._db.add(stock)
        await self._db.commit()
        await self._db.refresh(stock)
        return stock

    async def delete_by_code(self, stock_code: str) -> bool:
        result = await self._db.execute(delete(WatchedStock).where(WatchedStock.stock_code == stock_code))
        await self._db.commit()
        return result.rowcount > 0
