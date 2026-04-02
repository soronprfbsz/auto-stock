"""매매 이력 API 엔드포인트"""

from datetime import datetime

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.trade.schema import DailyPnlResponse, StockStatsResponse, TradeResponse, TradeStatsResponse
from app.api.trade.service import TradeService
from app.common.dependency import get_db, get_redis
from app.common.schema import ListResponse, PaginatedResponse, Pagination

router = APIRouter()


@router.get("", response_model=PaginatedResponse[TradeResponse])
async def get_trades(
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100, alias="perPage"),
    from_dt: datetime | None = Query(None, alias="from"),
    to_dt: datetime | None = Query(None, alias="to"),
    stock_code: str | None = Query(None, alias="stockCode"),
    db: AsyncSession = Depends(get_db),
):
    """매매 내역 조회 (필터, 페이징)"""
    service = TradeService(db)
    trades, total = await service.get_paginated(page, per_page, from_dt, to_dt, stock_code)
    items = [
        TradeResponse(
            id=t.id, stock_code=t.stock_code, stock_name=t.stock_name,
            side=t.side, order_type=t.order_type, quantity=t.quantity,
            price=t.price, total_amount=t.total_amount, status=t.status,
            strategy_type=t.strategy_type,
            ai_decision_id=t.ai_decision_id, kis_order_no=t.kis_order_no,
            executed_at=t.executed_at, created_at=t.created_at,
        )
        for t in trades
    ]
    return PaginatedResponse(
        items=items,
        pagination=Pagination(
            page=page, per_page=per_page, total_count=total,
            total_pages=-(-total // per_page) if total > 0 else 0,
        ),
    )


@router.get("/stats", response_model=TradeStatsResponse)
async def get_trade_stats(
    period: str = Query(default="all", pattern="^(today|week|month|all)$"),
    db: AsyncSession = Depends(get_db),
):
    """매매 통계 (period: today, week, month, all)"""
    service = TradeService(db)
    stats = await service.get_stats(period)
    return TradeStatsResponse(**stats)


@router.get("/daily-pnl", response_model=ListResponse[DailyPnlResponse])
async def get_daily_pnl(
    days: int = Query(30, ge=1, le=365),
    db: AsyncSession = Depends(get_db),
):
    """일별 손익 조회"""
    service = TradeService(db)
    data = await service.get_daily_pnl(days)
    return ListResponse(items=[DailyPnlResponse(**d) for d in data])


@router.get("/stats-by-stock", response_model=ListResponse[StockStatsResponse])
async def get_stats_by_stock(
    stock_code: str | None = Query(None, alias="stockCode"),
    db: AsyncSession = Depends(get_db),
):
    """종목별 거래 통계 (stockCode 지정 시 단일 종목)"""
    service = TradeService(db)
    data = await service.get_stats_by_stock(stock_code)
    return ListResponse(items=[StockStatsResponse(**d) for d in data])


@router.post("/fix-stock-names", summary="종목명 누락 일괄 수정")
async def fix_stock_names(
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
):
    """stock_name이 stock_code와 동일한 거래 레코드의 종목명을 KIS API로 일괄 수정"""
    import re

    from sqlalchemy import select, update

    from app.api.trade.model import Trade
    from app.external.kis.auth import KisAuth, get_trading_mode
    from app.external.kis.domestic_stock import KisDomesticStock
    from app.external.kis.rest_client import KisRestClient

    # stock_name이 숫자 6자리(= stock_code)인 레코드 찾기
    result = await db.execute(
        select(Trade.stock_code).where(
            Trade.stock_name.regexp_match(r"^\d{6}$")
        ).distinct()
    )
    bad_codes = [row.stock_code for row in result.all()]

    if not bad_codes:
        return {"fixed": 0, "message": "수정할 레코드 없음"}

    mode = await get_trading_mode(redis)
    auth = KisAuth(redis_client=redis, mode=mode)
    kis = KisDomesticStock(KisRestClient(auth))

    fixed = 0
    for code in bad_codes:
        try:
            price = await kis.get_price(code)
            name = price.stock_name
            if name and name != code:
                await db.execute(
                    update(Trade).where(
                        Trade.stock_code == code,
                        Trade.stock_name == code,
                    ).values(stock_name=name)
                )
                fixed += 1
        except Exception:
            pass

    await db.commit()
    return {"fixed": fixed, "codes": bad_codes, "message": f"{fixed}개 종목 수정 완료"}


@router.get("/{trade_id}", response_model=TradeResponse)
async def get_trade(trade_id: str, db: AsyncSession = Depends(get_db)):
    """매매 상세 조회"""
    service = TradeService(db)
    t = await service.get_by_id(trade_id)
    return TradeResponse(
        id=t.id, stock_code=t.stock_code, stock_name=t.stock_name,
        side=t.side, order_type=t.order_type, quantity=t.quantity,
        price=t.price, total_amount=t.total_amount, status=t.status,
        ai_decision_id=t.ai_decision_id, kis_order_no=t.kis_order_no,
        executed_at=t.executed_at, created_at=t.created_at,
    )
