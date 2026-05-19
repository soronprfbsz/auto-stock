"""감시 종목 API 엔드포인트"""

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dependency import get_db, get_redis
from app.common.schema import ListResponse
from app.domains.stock.schemas import (
    ChartPeriod,
    ChartPointResponse,
    StockCreateRequest,
    StockPriceResponse,
    StockResponse,
    StockSearchResult,
)
from app.domains.stock.services import StockService

router = APIRouter()


@router.get("", response_model=ListResponse[StockResponse])
async def get_stocks(db: AsyncSession = Depends(get_db)):
    """감시 종목 목록 조회"""
    service = StockService(db)
    stocks = await service.get_all()
    items = [
        StockResponse(
            id=s.id,
            stock_code=s.stock_code,
            stock_name=s.stock_name,
            market=s.market,
            is_active=s.is_active,
            created_at=s.created_at,
            updated_at=s.updated_at,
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
        id=stock.id,
        stock_code=stock.stock_code,
        stock_name=stock.stock_name,
        market=stock.market,
        is_active=stock.is_active,
        created_at=stock.created_at,
        updated_at=stock.updated_at,
    )


@router.get("/search", response_model=ListResponse[StockSearchResult])
async def search_stocks(q: str = Query(min_length=1)):
    """종목 검색 (네이버 금융 자동완성)"""
    items = await StockService.search_stocks(q)
    return ListResponse(items=items)


@router.get("/{stock_code}/price", response_model=StockPriceResponse)
async def get_stock_price(
    stock_code: str,
    redis_client: aioredis.Redis = Depends(get_redis),
):
    """종목 현재가 조회"""
    return await StockService.get_price(stock_code, redis_client)


@router.get("/{stock_code}/chart", response_model=ListResponse[ChartPointResponse])
async def get_stock_chart(
    stock_code: str,
    period: ChartPeriod = Query(default=ChartPeriod.ONE_DAY),
    date: str | None = Query(default=None),
    date_from: str | None = Query(default=None, alias="from"),
    date_to: str | None = Query(default=None, alias="to"),
    db: AsyncSession = Depends(get_db),
    redis_client: aioredis.Redis = Depends(get_redis),
):
    """종목 차트 데이터 조회"""
    items = await StockService.get_chart_data(
        stock_code, period, redis_client, db, date=date, date_from=date_from, date_to=date_to
    )
    return ListResponse(items=items)


@router.delete("/{stock_code}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_stock(stock_code: str, db: AsyncSession = Depends(get_db)):
    """감시 종목 삭제"""
    service = StockService(db)
    await service.delete(stock_code)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
