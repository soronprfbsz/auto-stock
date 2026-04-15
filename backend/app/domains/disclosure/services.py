"""공시 분석 비즈니스 로직"""

import json

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.disclosure.repositories import DisclosureRepository
from app.domains.disclosure.schemas import CollectResultResponse, DisclosureResponse
from app.domains.disclosure.score_utils import normalize_score_100, normalize_threshold_100
from app.domains.setting.repositories import SettingRepository
from app.worker.trading.strategy.swing.analyzer import SwingAnalyzer
from app.worker.trading.strategy.swing.collector import SwingDisclosureCollector

logger = structlog.get_logger()


class DisclosureService:
    def __init__(self, db: AsyncSession, trading_mode: str = "mock") -> None:
        self._db = db
        self._repo = DisclosureRepository(db, trading_mode=trading_mode)
        self._trading_mode = trading_mode

    async def get_paginated(
        self,
        page: int = 1,
        per_page: int = 20,
        stock_code: str | None = None,
        scored_only: bool = False,
        strategy_type: str | None = None,
        status: str | None = None,
        date_from=None,
        date_to=None,
    ) -> tuple[list[DisclosureResponse], int]:
        """공시 목록 페이징 조회 — 응답 DTO 변환 포함"""
        items, total = await self._repo.find_paginated(
            page,
            per_page,
            stock_code,
            scored_only,
            strategy_type=strategy_type,
            status=status,
            date_from=date_from,
            date_to=date_to,
        )
        responses = [
            DisclosureResponse(
                id=d.id,
                rcept_no=d.rcept_no,
                strategy_config_id=d.strategy_config_id,
                stock_code=d.stock_code,
                corp_name=d.corp_name,
                report_nm=d.report_nm,
                rcept_dt=d.rcept_dt,
                event_type=d.event_type,
                ai_score=normalize_score_100(d.ai_score, d.entry_score),
                ai_sentiment=d.ai_sentiment,
                ai_reasoning=d.ai_reasoning,
                is_actionable=d.is_actionable,
                risk_flags=d.risk_flags,
                exclude_reason=d.exclude_reason,
                entry_score=normalize_score_100(d.ai_score, d.entry_score),
                entered_price=d.entered_price,
                entered_at=d.entered_at,
                exit_due_at=d.exit_due_at,
                created_at=d.created_at,
            )
            for d in items
        ]
        return responses, total

    async def collect_and_analyze(self) -> CollectResultResponse:
        """수동 공시 수집 + AI 분석 트리거"""
        # 1. DART 공시 수집
        collector = SwingDisclosureCollector(self._db, trading_mode=self._trading_mode)
        new_disclosures = await collector.collect_today()

        if not new_disclosures:
            return CollectResultResponse(
                collected=0,
                analyzed=0,
                actionable=0,
                message="오늘 신규 공시가 없습니다.",
            )

        # 2. 긍정 공시 필터링
        positive = [
            d
            for d in new_disclosures
            if not d.exclude_reason and SwingDisclosureCollector.is_positive_disclosure(d.report_nm)
        ]

        if not positive:
            return CollectResultResponse(
                collected=len(new_disclosures),
                analyzed=0,
                actionable=0,
                message=f"{len(new_disclosures)}건 수집, 긍정 공시 없음.",
            )

        # 3. AI 분석 + 점수 부여
        repo = SettingRepository(self._db)
        strategy_cfg = await repo.find_active_strategy_config("strategy")
        min_score = normalize_threshold_100(
            (strategy_cfg.config if strategy_cfg else {}).get("min_ai_score", 20),
            default=50.0,
        )

        analyzer = SwingAnalyzer()
        actionable_count = 0
        for d in positive:
            try:
                result = await analyzer.analyze(d)
                normalized_score = normalize_score_100(result.final_score)
                d.ai_score = normalized_score
                d.ai_sentiment = result.sentiment
                d.ai_reasoning = result.reasoning
                d.event_type = result.event_type
                d.risk_flags = json.dumps(result.risk_flags) if result.risk_flags else None
                d.entry_score = normalized_score
                d.is_actionable = (normalized_score or 0) >= min_score and not result.risk_flags
                if d.is_actionable:
                    actionable_count += 1
            except Exception as e:
                logger.error("공시 AI 분석 실패", rcept_no=d.rcept_no, error=str(e))

        await self._db.commit()

        return CollectResultResponse(
            collected=len(new_disclosures),
            analyzed=len(positive),
            actionable=actionable_count,
            message=f"{len(new_disclosures)}건 수집, {len(positive)}건 분석, {actionable_count}건 매수 후보.",
        )
