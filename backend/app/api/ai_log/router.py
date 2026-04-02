from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.ai_log.schema import AiLogResponse
from app.api.ai_log.service import AiLogService
from app.api.stock.model import Stock
from app.common.dependency import get_db
from app.common.schema import PaginatedResponse, Pagination

router = APIRouter()


async def _load_stock_names(db: AsyncSession) -> dict[str, str]:
    result = await db.execute(select(Stock.stock_code, Stock.stock_name))
    return {row.stock_code: row.stock_name for row in result.all()}


@router.get("", response_model=PaginatedResponse[AiLogResponse])
async def get_ai_logs(
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100, alias="perPage"),
    stock_code: str | None = Query(None, alias="stockCode"),
    db: AsyncSession = Depends(get_db),
):
    service = AiLogService(db)
    decisions, total = await service.get_paginated(page, per_page, stock_code)
    name_map = await _load_stock_names(db)
    items = [
        AiLogResponse(
            id=d.id, stock_code=d.stock_code,
            stock_name=name_map.get(d.stock_code),
            strategy_type=d.strategy_type,
            decision=d.decision,
            confidence=float(d.confidence) if d.confidence else None,
            indicator_snapshot=d.indicator_snapshot, prompt_text=d.prompt_text,
            response_text=d.response_text, provider=d.provider, model=d.model,
            token_usage_input=d.token_usage_input, token_usage_output=d.token_usage_output,
            cost_usd=float(d.cost_usd) if d.cost_usd else None,
            decided_at=d.decided_at, created_at=d.created_at,
        )
        for d in decisions
    ]
    return PaginatedResponse(
        items=items,
        pagination=Pagination(page=page, per_page=per_page, total_count=total, total_pages=-(-total // per_page) if total > 0 else 0),
    )


@router.get("/{decision_id}", response_model=AiLogResponse)
async def get_ai_log(decision_id: str, db: AsyncSession = Depends(get_db)):
    service = AiLogService(db)
    d = await service.get_by_id(decision_id)
    return AiLogResponse(
        id=d.id, stock_code=d.stock_code, decision=d.decision,
        confidence=float(d.confidence) if d.confidence else None,
        indicator_snapshot=d.indicator_snapshot, prompt_text=d.prompt_text,
        response_text=d.response_text, provider=d.provider, model=d.model,
        token_usage_input=d.token_usage_input, token_usage_output=d.token_usage_output,
        cost_usd=float(d.cost_usd) if d.cost_usd else None,
        decided_at=d.decided_at, created_at=d.created_at,
    )
