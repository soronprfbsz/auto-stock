"""감시 종목 API 엔드포인트"""

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dependency import get_db
from app.common.schema import ListResponse
from app.stock.schema import StockCreateRequest, StockResponse
from app.stock.service import StockService

router = APIRouter()


@router.get("", response_model=ListResponse[StockResponse])
async def get_stocks(db: AsyncSession = Depends(get_db)):
    """감시 종목 목록 조회"""
    service = StockService(db)
    stocks = await service.get_all()
    items = [
        StockResponse(
            id=s.id, stock_code=s.stock_code, stock_name=s.stock_name,
            market=s.market, is_active=s.is_active,
            created_at=s.created_at, updated_at=s.updated_at,
        )
        for s in stocks
    ]
    return ListResponse(items=items)


@router.post("", response_model=StockResponse, status_code=status.HTTP_201_CREATED)
async def create_stock(request: StockCreateRequest, db: AsyncSession = Depends(get_db)):
    """감시 종목 등록"""
    service = StockService(db)
    stock = await service.create(request)
    return StockResponse(
        id=stock.id, stock_code=stock.stock_code, stock_name=stock.stock_name,
        market=stock.market, is_active=stock.is_active,
        created_at=stock.created_at, updated_at=stock.updated_at,
    )


@router.delete("/{stock_code}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_stock(stock_code: str, db: AsyncSession = Depends(get_db)):
    """감시 종목 삭제"""
    service = StockService(db)
    await service.delete(stock_code)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
