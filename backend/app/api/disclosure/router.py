"""공시 분석 API"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.disclosure.repository import DisclosureRepository
from app.api.disclosure.schema import DisclosureResponse
from app.common.dependency import get_db
from app.common.schema import PaginatedResponse

router = APIRouter()


@router.get("", response_model=PaginatedResponse[DisclosureResponse])
async def get_disclosures(
    page: int = Query(1, ge=1),
    per_page: int = Query(20, alias="perPage", ge=1, le=100),
    stock_code: str = Query(None, alias="stockCode"),
    scored_only: bool = Query(False, alias="scoredOnly"),
    db: AsyncSession = Depends(get_db),
):
    """공시 목록 조회 (AI 점수 포함)"""
    repo = DisclosureRepository(db)
    items, total = await repo.find_paginated(page, per_page, stock_code, scored_only)
    return PaginatedResponse(
        items=[
            DisclosureResponse(
                id=d.id,
                rcept_no=d.rcept_no,
                stock_code=d.stock_code,
                corp_name=d.corp_name,
                report_nm=d.report_nm,
                rcept_dt=d.rcept_dt,
                event_type=d.event_type,
                ai_score=d.ai_score,
                ai_sentiment=d.ai_sentiment,
                ai_reasoning=d.ai_reasoning,
                is_actionable=d.is_actionable,
                risk_flags=d.risk_flags,
                exclude_reason=d.exclude_reason,
                entry_score=d.entry_score,
                entered_price=d.entered_price,
                entered_at=d.entered_at,
                exit_due_at=d.exit_due_at,
                created_at=d.created_at,
            )
            for d in items
        ],
        pagination={"page": page, "per_page": per_page, "total_count": total, "total_pages": (total + per_page - 1) // per_page},
    )
