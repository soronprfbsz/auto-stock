"""감시 종목 비즈니스 로직"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.exception import StockAlreadyExistsError, StockNotFoundError
from app.stock.model import WatchedStock
from app.stock.repository import StockRepository
from app.stock.schema import StockCreateRequest


class StockService:
    def __init__(self, db: AsyncSession) -> None:
        self._repo = StockRepository(db)

    async def get_all(self) -> list[WatchedStock]:
        return await self._repo.find_all()

    async def create(self, request: StockCreateRequest) -> WatchedStock:
        # 중복 체크
        existing = await self._repo.find_by_code(request.stock_code)
        if existing:
            raise StockAlreadyExistsError()

        stock = WatchedStock(
            stock_code=request.stock_code,
            stock_name=request.stock_name,
            market=request.market,
        )
        return await self._repo.create(stock)

    async def delete(self, stock_code: str) -> None:
        is_deleted = await self._repo.delete_by_code(stock_code)
        if not is_deleted:
            raise StockNotFoundError()
