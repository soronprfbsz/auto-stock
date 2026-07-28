"""매매 이력 API 엔드포인트"""

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dependency import get_db, get_redis
from app.common.market.timezone import kst_date_range_to_utc
from app.common.schema import ListResponse, PaginatedResponse, Pagination
from app.domains.trade.schemas import DailyPnlResponse, StockStatsResponse, TradeResponse, TradeStatsResponse
from app.domains.trade.services import TradeService
from app.external.kis.auth import get_trading_mode

router = APIRouter()


@router.get("", response_model=PaginatedResponse[TradeResponse])
async def get_trades(
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100, alias="perPage"),
    from_date: str | None = Query(None, alias="from", description="YYYY-MM-DD (KST 기준) 또는 ISO 8601"),
    to_date: str | None = Query(None, alias="to", description="YYYY-MM-DD (KST 기준, 그날 포함) 또는 ISO 8601"),
    stock_code: str | None = Query(None, alias="stockCode"),
    strategy_type: str | None = Query(None, alias="strategyType"),
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
):
    """매매 내역 조회 (필터, 페이징)

    from/to 는 프론트가 보내는 **KST 날짜**를 KST 하루 전체로 해석한다
    (`kst_date_range_to_utc`). 과거엔 UTC 자정으로 해석해 from==to 조회가 0건이었고
    KST 장전 08:30 체결이 누락됐다.
    """
    mode = await get_trading_mode(redis)
    from_dt, to_dt = kst_date_range_to_utc(from_date, to_date)
    service = TradeService(db, trading_mode=mode)
    trades, total = await service.get_paginated(page, per_page, from_dt, to_dt, stock_code, strategy_type)

    # 페이지 내 매도 거래의 실현손익 (관련 종목 전체 이력 FIFO 매칭)
    sell_codes = {t.stock_code for t in trades if t.side == "sell"}
    pnl_by_trade_id, _ = await service.compute_sell_pnl(sell_codes)

    items = [
        TradeResponse(
            id=t.id,
            stock_code=t.stock_code,
            stock_name=t.stock_name,
            side=t.side,
            order_type=t.order_type,
            quantity=t.quantity,
            price=t.price,
            total_amount=t.total_amount,
            status=t.status,
            strategy_type=t.strategy_type,
            trade_reason=t.trade_reason,
            ai_decision_id=t.ai_decision_id,
            kis_order_no=t.kis_order_no,
            executed_at=t.executed_at,
            created_at=t.created_at,
            realized_profit=pnl_by_trade_id.get(t.id, {}).get("profit") if t.side == "sell" else None,
            realized_profit_rate=(
                round(pnl_by_trade_id[t.id]["rate"] * 100, 2) if t.side == "sell" and t.id in pnl_by_trade_id else None
            ),
        )
        for t in trades
    ]
    return PaginatedResponse(
        items=items,
        pagination=Pagination(
            page=page,
            per_page=per_page,
            total_count=total,
            total_pages=-(-total // per_page) if total > 0 else 0,
        ),
    )


@router.get("/stats", response_model=TradeStatsResponse)
async def get_trade_stats(
    period: str = Query(default="all", pattern="^(today|week|month|all)$"),
    from_date: str | None = Query(None, alias="from", description="YYYY-MM-DD (KST 기준) 또는 ISO 8601"),
    to_date: str | None = Query(None, alias="to", description="YYYY-MM-DD (KST 기준, 그날 포함) 또는 ISO 8601"),
    strategy_type: str | None = Query(None, alias="strategyType"),
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
):
    """매매 통계 (from/to 우선, 없으면 period 폴백). 날짜는 KST 기준."""
    mode = await get_trading_mode(redis)
    from_dt, to_dt = kst_date_range_to_utc(from_date, to_date)
    service = TradeService(db, trading_mode=mode)
    stats = await service.get_stats(period, strategy_type, from_dt, to_dt)
    return TradeStatsResponse(**stats)


@router.get("/daily-pnl", response_model=ListResponse[DailyPnlResponse])
async def get_daily_pnl(
    days: int = Query(30, ge=1, le=365),
    strategy_type: str | None = Query(None, alias="strategyType"),
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
):
    """일별 손익 조회"""
    mode = await get_trading_mode(redis)
    service = TradeService(db, trading_mode=mode)
    data = await service.get_daily_pnl(days, strategy_type)
    return ListResponse(items=[DailyPnlResponse(**d) for d in data])


@router.get("/stats-by-stock", response_model=ListResponse[StockStatsResponse])
async def get_stats_by_stock(
    stock_code: str | None = Query(None, alias="stockCode"),
    period: str = Query(default="all", pattern="^(today|week|month|all)$"),
    from_date: str | None = Query(None, alias="from", description="YYYY-MM-DD (KST 기준) 또는 ISO 8601"),
    to_date: str | None = Query(None, alias="to", description="YYYY-MM-DD (KST 기준, 그날 포함) 또는 ISO 8601"),
    strategy_type: str | None = Query(None, alias="strategyType"),
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
):
    """종목별 거래 통계 (from/to 우선, 없으면 period 폴백). 날짜는 KST 기준."""
    from app.external.kis.factory import create_kis_stock

    from_dt, to_dt = kst_date_range_to_utc(from_date, to_date)
    mode = await get_trading_mode(redis)
    service = TradeService(db, trading_mode=mode)
    # stock 테이블에도 없어 코드로만 남은 종목명을 KIS로 보정(자가복구). 미해석 종목에만 호출됨.
    kis_stock = await create_kis_stock(redis)
    data = await service.get_stats_by_stock(stock_code, strategy_type, period, from_dt, to_dt, kis_stock=kis_stock)
    return ListResponse(items=[StockStatsResponse(**d) for d in data])


@router.post("/reconcile", summary="KIS 체결가로 DB Trade 가격 보정")
async def reconcile_trades(
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
):
    """KIS 당일 체결 내역으로 DB Trade 가격/수량 보정 (수동 트리거)"""
    from app.external.kis.factory import create_kis_stock
    from app.worker.trading.jobs.trade_reconciler import reconcile_today_trades

    mode = await get_trading_mode(redis)
    kis_stock = await create_kis_stock(redis)
    updated = await reconcile_today_trades(db, kis_stock, mode)
    return {"updated": updated, "mode": mode}


@router.post("/fix-stock-names", summary="종목명 누락 일괄 수정")
async def fix_stock_names(
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
):
    """stock_name이 stock_code와 동일한 거래 레코드를 stock 테이블 + KIS API로 일괄 수정"""
    from sqlalchemy import select, update

    from app.common.stock.resolver import resolve_stock_name
    from app.domains.trade.models import Trade
    from app.external.kis.factory import create_kis_stock

    result = await db.execute(select(Trade.stock_code).where(Trade.stock_name.regexp_match(r"^\d{6}$")).distinct())
    bad_codes = [row.stock_code for row in result.all()]

    if not bad_codes:
        return {"fixed": 0, "message": "수정할 레코드 없음"}

    kis = await create_kis_stock(redis)

    fixed = 0
    for code in bad_codes:
        name = await resolve_stock_name(db, code, kis)
        if name and name != code:
            await db.execute(
                update(Trade)
                .where(
                    Trade.stock_code == code,
                    Trade.stock_name == code,
                )
                .values(stock_name=name)
            )
            fixed += 1

    await db.commit()
    return {"fixed": fixed, "codes": bad_codes, "message": f"{fixed}개 종목 수정 완료"}


@router.get("/{trade_id}", response_model=TradeResponse)
async def get_trade(
    trade_id: str,
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
):
    """매매 상세 조회"""
    mode = await get_trading_mode(redis)
    service = TradeService(db, trading_mode=mode)
    t = await service.get_by_id(trade_id)
    return TradeResponse(
        id=t.id,
        stock_code=t.stock_code,
        stock_name=t.stock_name,
        side=t.side,
        order_type=t.order_type,
        quantity=t.quantity,
        price=t.price,
        total_amount=t.total_amount,
        status=t.status,
        strategy_type=t.strategy_type,
        trade_reason=t.trade_reason,
        ai_decision_id=t.ai_decision_id,
        kis_order_no=t.kis_order_no,
        executed_at=t.executed_at,
        created_at=t.created_at,
    )
