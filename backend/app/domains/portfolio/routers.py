import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dependency import get_db, get_redis
from app.common.schema import ListResponse
from app.domains.portfolio.schemas import (
    BalanceResponse,
    EquityCurvePoint,
    ExecutionResponse,
    HoldingDetailResponse,
    HoldingResponse,
    TodayTradesSummaryResponse,
)
from app.domains.portfolio.services import PortfolioService
from app.external.kis.auth import get_trading_mode

router = APIRouter()


@router.get("", response_model=ListResponse[HoldingResponse])
async def get_portfolio(
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
):
    """보유 종목 목록"""
    mode = await get_trading_mode(redis)
    service = PortfolioService(db, trading_mode=mode)
    holdings = await service.get_all()
    items = [
        HoldingResponse(
            id=h.id,
            stock_code=h.stock_code,
            stock_name=h.stock_name,
            strategy_type=h.strategy_type,
            quantity=h.quantity,
            average_buy_price=h.average_buy_price,
            created_at=h.created_at,
            updated_at=h.updated_at,
        )
        for h in holdings
    ]
    return ListResponse(items=items)


@router.get("/balance", response_model=BalanceResponse)
async def get_balance(
    db: AsyncSession = Depends(get_db),
    redis_client: aioredis.Redis = Depends(get_redis),
):
    """계좌 잔고 조회"""
    return await PortfolioService.get_balance(redis_client, db)


@router.get("/holdings-detail", response_model=list[HoldingDetailResponse])
async def get_holdings_detail(
    db: AsyncSession = Depends(get_db),
    redis_client: aioredis.Redis = Depends(get_redis),
):
    """보유종목 상세 (KIS 잔고 + 공시/청산 조건)"""
    return await PortfolioService.get_holdings_detail(db, redis_client)


@router.get("/today-trades", response_model=TodayTradesSummaryResponse)
async def get_today_trades(
    db: AsyncSession = Depends(get_db),
    redis_client: aioredis.Redis = Depends(get_redis),
):
    """당일 체결 요약 (DB 기반, simulated 포함)"""
    return await PortfolioService.get_today_trades(redis_client, db)


@router.post("/sync-holdings")
async def sync_holdings(
    db: AsyncSession = Depends(get_db),
    redis_client: aioredis.Redis = Depends(get_redis),
):
    """KIS 잔고와 DB Holding 테이블 동기화 (잔존 데이터 정리)"""
    result = await PortfolioService.sync_holdings_with_kis(redis_client, db)
    return result


@router.get("/executions", response_model=list[ExecutionResponse])
async def get_recent_executions(
    db: AsyncSession = Depends(get_db),
    redis_client: aioredis.Redis = Depends(get_redis),
):
    """당일 체결 내역 (KIS 우선 + 전략 정보)"""
    return await PortfolioService.get_recent_executions(redis_client, db)


@router.get("/equity-curve", response_model=ListResponse[EquityCurvePoint])
async def get_equity_curve(
    days: int = Query(default=30, ge=1, le=365),
    db: AsyncSession = Depends(get_db),
    redis_client: aioredis.Redis = Depends(get_redis),
):
    """30일 자산 곡선 (trade 기반 시뮬레이션)."""
    items = await PortfolioService.get_equity_curve(redis_client, db, days=days)
    return ListResponse(items=items)
