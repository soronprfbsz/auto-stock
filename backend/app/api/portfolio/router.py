import redis.asyncio as aioredis
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dependency import get_db, get_redis
from app.common.schema import ListResponse
from app.api.portfolio.schema import BalanceResponse, HoldingResponse
from app.api.portfolio.service import PortfolioService

router = APIRouter()


@router.get("", response_model=ListResponse[HoldingResponse])
async def get_portfolio(db: AsyncSession = Depends(get_db)):
    """보유 종목 목록"""
    service = PortfolioService(db)
    holdings = await service.get_all()
    name_map = await service.get_stock_name_map()
    items = [
        HoldingResponse(
            id=h.id, stock_code=h.stock_code,
            stock_name=name_map.get(h.stock_code, h.stock_code),
            quantity=h.quantity, average_buy_price=h.average_buy_price,
            total_invest_amount=h.total_invest_amount,
            created_at=h.created_at, updated_at=h.updated_at,
        )
        for h in holdings
    ]
    return ListResponse(items=items)


@router.get("/balance", response_model=BalanceResponse)
async def get_balance(
    redis_client: aioredis.Redis = Depends(get_redis),
):
    """계좌 잔고 조회"""
    return await PortfolioService.get_balance(redis_client)
