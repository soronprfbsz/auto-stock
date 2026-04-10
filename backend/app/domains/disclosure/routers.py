"""공시 분석 API"""

import json

import redis.asyncio as aioredis
import structlog
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dependency import get_db, get_redis
from app.common.schema import PaginatedResponse
from app.domains.disclosure.repositories import DisclosureRepository
from app.domains.disclosure.schemas import CollectResultResponse, DisclosureResponse
from app.domains.setting.repositories import SettingRepository
from app.external.kis.auth import get_trading_mode
from app.worker.trading.strategy.swing.analyzer import SwingAnalyzer
from app.worker.trading.strategy.swing.collector import SwingDisclosureCollector

logger = structlog.get_logger()

router = APIRouter()


@router.get("", response_model=PaginatedResponse[DisclosureResponse])
async def get_disclosures(
    page: int = Query(1, ge=1),
    per_page: int = Query(20, alias="perPage", ge=1, le=100),
    stock_code: str = Query(None, alias="stockCode"),
    scored_only: bool = Query(False, alias="scoredOnly"),
    strategy_type: str = Query(None, alias="strategyType"),
    status: str = Query(None),
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
):
    """매수 대상 목록 조회 (전략별, 상태별 필터 지원)"""
    mode = await get_trading_mode(redis)
    repo = DisclosureRepository(db, trading_mode=mode)
    items, total = await repo.find_paginated(
        page, per_page, stock_code, scored_only,
        strategy_type=strategy_type, status=status,
    )
    return PaginatedResponse[DisclosureResponse](
        items=[
            DisclosureResponse(
                id=d.id,
                rcept_no=d.rcept_no,
                strategy_config_id=d.strategy_config_id,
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


@router.post("/collect", response_model=CollectResultResponse)
async def collect_and_analyze(
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
):
    """수동 공시 수집 + AI 분석 트리거"""
    mode = await get_trading_mode(redis)
    # 1. DART 공시 수집
    collector = SwingDisclosureCollector(db, trading_mode=mode)
    new_disclosures = await collector.collect_today()

    if not new_disclosures:
        return CollectResultResponse(
            collected=0, analyzed=0, actionable=0, message="오늘 신규 공시가 없습니다.",
        )

    # 2. 긍정 공시 필터링
    positive = [
        d for d in new_disclosures
        if not d.exclude_reason and SwingDisclosureCollector.is_positive_disclosure(d.report_nm)
    ]

    if not positive:
        return CollectResultResponse(
            collected=len(new_disclosures), analyzed=0, actionable=0,
            message=f"{len(new_disclosures)}건 수집, 긍정 공시 없음.",
        )

    # 3. AI 분석 + 점수 부여
    repo = SettingRepository(db)
    strategy_cfg = await repo.find_active_strategy_config("strategy")
    min_score = (strategy_cfg.config if strategy_cfg else {}).get("min_ai_score", 20)

    analyzer = SwingAnalyzer()
    actionable_count = 0
    for d in positive:
        try:
            result = await analyzer.analyze(d)
            d.ai_score = result.final_score
            d.ai_sentiment = result.sentiment
            d.ai_reasoning = result.reasoning
            d.event_type = result.event_type
            d.risk_flags = json.dumps(result.risk_flags) if result.risk_flags else None
            d.entry_score = result.final_score
            d.is_actionable = result.final_score >= min_score and not result.risk_flags
            if d.is_actionable:
                actionable_count += 1
        except Exception as e:
            logger.error("공시 AI 분석 실패", rcept_no=d.rcept_no, error=str(e))

    await db.commit()

    return CollectResultResponse(
        collected=len(new_disclosures),
        analyzed=len(positive),
        actionable=actionable_count,
        message=f"{len(new_disclosures)}건 수집, {len(positive)}건 분석, {actionable_count}건 매수 후보.",
    )
