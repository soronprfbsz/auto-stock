from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dependency import get_db
from app.common.schema import ListResponse
from app.portfolio.schema import HoldingResponse
from app.portfolio.service import PortfolioService

router = APIRouter()


@router.get("", response_model=ListResponse[HoldingResponse])
async def get_portfolio(db: AsyncSession = Depends(get_db)):
    """보유 종목 목록"""
    service = PortfolioService(db)
    holdings = await service.get_all()
    items = [
        HoldingResponse(
            id=h.id, stock_code=h.stock_code, stock_name=h.stock_name,
            quantity=h.quantity, average_buy_price=h.average_buy_price,
            total_invest_amount=h.total_invest_amount,
            created_at=h.created_at, updated_at=h.updated_at,
        )
        for h in holdings
    ]
    return ListResponse(items=items)
