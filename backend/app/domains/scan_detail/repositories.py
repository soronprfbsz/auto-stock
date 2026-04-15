"""스크리닝 상세 DB 접근"""

from datetime import datetime

from sqlalchemy import func as sa_func
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.utils.strategy_filter import parse_strategy_types
from app.domains.scan_detail.models import ScanDetail
from app.domains.scan_log.models import ScanLog

PIPELINE_PHASES = [
    "signal",
    "ai_pass",
    "ai_block",
    "quality_pass",
    "quality_block",
    "risk_block",
    "max_holdings_block",
    "already_holding",
    "price_block",
    "order_failed",
    "entry",
]


class ScanDetailRepository:
    def __init__(self, db: AsyncSession, trading_mode: str = "mock") -> None:
        self._db = db
        self._trading_mode = trading_mode

    async def find_by_scan_log(self, scan_log_id: str, phase: str | None = None) -> list:
        """특정 스캔 로그의 상세 조회"""
        query = (
            select(ScanDetail, ScanLog.strategy_type.label("log_strategy_type"))
            .join(ScanLog, ScanDetail.scan_log_id == ScanLog.id, isouter=True)
            .where(
                ScanDetail.scan_log_id == scan_log_id,
                ScanDetail.trading_mode == self._trading_mode,
            )
        )

        if phase:
            query = query.where(ScanDetail.phase == phase)

        query = query.order_by(ScanDetail.created_at.desc())
        return (await self._db.execute(query)).all()

    async def find_cross_scan_phases(
        self,
        codes: set[str],
        scan_log_id: str,
        lookback: datetime,
        scan_time: datetime,
    ) -> list:
        """이전 스캔의 파이프라인 진행 보충 조회"""
        query = (
            select(ScanDetail, ScanLog.strategy_type.label("log_strategy_type"))
            .join(ScanLog, ScanDetail.scan_log_id == ScanLog.id, isouter=True)
            .where(
                ScanDetail.stock_code.in_(codes),
                ScanDetail.scan_log_id != scan_log_id,
                ScanDetail.phase.in_(PIPELINE_PHASES),
                ScanDetail.trading_mode == self._trading_mode,
                ScanDetail.created_at >= lookback,
                ScanDetail.created_at <= scan_time,
            )
            .order_by(ScanDetail.created_at.desc())
        )
        return (await self._db.execute(query)).all()

    async def find_by_stock_paginated(
        self,
        stock_code: str,
        strategy_type: str | None = None,
        phase: str | None = None,
        from_dt: datetime | None = None,
        to_dt: datetime | None = None,
        page: int = 1,
        per_page: int = 50,
    ) -> tuple[list, int]:
        """종목별 파이프라인 이력 페이징 조회"""
        effective_strategy = sa_func.coalesce(
            ScanDetail.strategy_type,
            ScanLog.strategy_type,
        )

        base = (
            select(ScanDetail, ScanLog.strategy_type.label("log_strategy_type"))
            .join(ScanLog, ScanDetail.scan_log_id == ScanLog.id, isouter=True)
            .where(ScanDetail.stock_code == stock_code, ScanDetail.trading_mode == self._trading_mode)
        )
        count_base = (
            select(sa_func.count())
            .select_from(ScanDetail)
            .join(ScanLog, ScanDetail.scan_log_id == ScanLog.id, isouter=True)
            .where(ScanDetail.stock_code == stock_code, ScanDetail.trading_mode == self._trading_mode)
        )

        types = parse_strategy_types(strategy_type)
        if types:
            cond = effective_strategy == types[0] if len(types) == 1 else effective_strategy.in_(types)
            base = base.where(cond)
            count_base = count_base.where(cond)
        if phase:
            base = base.where(ScanDetail.phase == phase)
            count_base = count_base.where(ScanDetail.phase == phase)
        if from_dt:
            base = base.where(ScanDetail.created_at >= from_dt)
            count_base = count_base.where(ScanDetail.created_at >= from_dt)
        if to_dt:
            base = base.where(ScanDetail.created_at < to_dt)
            count_base = count_base.where(ScanDetail.created_at < to_dt)

        total = (await self._db.execute(count_base)).scalar() or 0
        results = (
            await self._db.execute(
                base.order_by(ScanDetail.created_at.desc()).offset((page - 1) * per_page).limit(per_page)
            )
        ).all()

        return results, total

    async def find_by_pipeline(self, pipeline_id: str) -> list[ScanDetail]:
        """pipeline_id에 속한 모든 ScanDetail 조회 (시간 오름차순)"""
        query = (
            select(ScanDetail)
            .where(
                ScanDetail.pipeline_id == pipeline_id,
                ScanDetail.trading_mode == self._trading_mode,
            )
            .order_by(ScanDetail.created_at.asc())
        )
        return list((await self._db.execute(query)).scalars().all())
