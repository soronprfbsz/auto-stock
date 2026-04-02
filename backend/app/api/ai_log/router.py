from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.ai_log.schema import AiLogResponse
from app.api.ai_log.service import AiLogService
from app.api.trade.model import Trade
from app.common.dependency import get_db
from app.common.schema import PaginatedResponse, Pagination

router = APIRouter()


async def _build_strategy_map(db: AsyncSession, decision_ids: list[str]) -> dict[str, str]:
    """ai_decision_id → strategy_type 매핑"""
    if not decision_ids:
        return {}
    result = await db.execute(
        select(Trade.ai_decision_id, Trade.strategy_type).where(
            Trade.ai_decision_id.in_(decision_ids),
            Trade.strategy_type.isnot(None),
        )
    )
    return {row.ai_decision_id: row.strategy_type for row in result.all()}


@router.get("", response_model=PaginatedResponse[AiLogResponse])
async def get_ai_logs(
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100, alias="perPage"),
    stock_code: str | None = Query(None, alias="stockCode"),
    db: AsyncSession = Depends(get_db),
):
    service = AiLogService(db)
    decisions, total = await service.get_paginated(page, per_page, stock_code)
    strategy_map = await _build_strategy_map(db, [d.id for d in decisions])
    items = [
        AiLogResponse(
            id=d.id, stock_code=d.stock_code,
            strategy_type=strategy_map.get(d.id),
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
