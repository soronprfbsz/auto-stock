"""매매 이력 API 엔드포인트"""

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dependency import get_db
from app.common.schema import PaginatedResponse, Pagination
from app.api.trade.schema import TradeResponse, TradeStatsResponse
from app.api.trade.service import TradeService

router = APIRouter()


@router.get("", response_model=PaginatedResponse[TradeResponse])
async def get_trades(
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100, alias="perPage"),
    from_dt: datetime | None = Query(None, alias="from"),
    to_dt: datetime | None = Query(None, alias="to"),
    db: AsyncSession = Depends(get_db),
):
    """매매 내역 조회 (필터, 페이징)"""
    service = TradeService(db)
    trades, total = await service.get_paginated(page, per_page, from_dt, to_dt)
    items = [
        TradeResponse(
            id=t.id, stock_code=t.stock_code, stock_name=t.stock_name,
            side=t.side, order_type=t.order_type, quantity=t.quantity,
            price=t.price, total_amount=t.total_amount, status=t.status,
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
