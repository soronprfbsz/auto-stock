"""스크리닝 로그 DB 접근"""

from datetime import datetime

from sqlalchemy import case, distinct, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.utils.strategy_filter import apply_strategy_filter
from app.domains.scan_detail.models import ScanDetail
from app.domains.scan_log.models import ScanLog
from app.domains.setting.models import StrategyConfig


class ScanLogRepository:
    def __init__(self, db: AsyncSession, trading_mode: str = "mock") -> None:
        self._db = db
        self._trading_mode = trading_mode

    async def find_paginated(
        self,
        page: int = 1,
        per_page: int = 20,
        strategy_type: str | None = None,
        from_dt: datetime | None = None,
        to_dt: datetime | None = None,
    ) -> tuple[list[ScanLog], int]:
        """스크리닝 로그 페이징 조회"""
        query = select(ScanLog).where(ScanLog.trading_mode == self._trading_mode)
        count_query = select(func.count()).select_from(ScanLog).where(ScanLog.trading_mode == self._trading_mode)

        query = apply_strategy_filter(query, ScanLog.strategy_type, strategy_type)
        count_query = apply_strategy_filter(count_query, ScanLog.strategy_type, strategy_type)

        if from_dt:
            query = query.where(ScanLog.scanned_at >= from_dt)
            count_query = count_query.where(ScanLog.scanned_at >= from_dt)
        if to_dt:
            query = query.where(ScanLog.scanned_at < to_dt)
            count_query = count_query.where(ScanLog.scanned_at < to_dt)

        total = (await self._db.execute(count_query)).scalar() or 0
        logs = (
            (
                await self._db.execute(
                    query.order_by(ScanLog.scanned_at.desc()).offset((page - 1) * per_page).limit(per_page)
                )
            )
            .scalars()
            .all()
        )

        return list(logs), total

    async def get_funnel_summary(
        self,
        from_dt: datetime | None,
        to_dt: datetime | None,
        strategy_types: list[str] | None = None,
    ) -> list:
        """전략별 퍼널 요약 (ScanLog 필드 SUM 집계)"""
        stmt = (
            select(
                ScanLog.strategy_type,
                func.sum(ScanLog.total_checked).label("total_scanned"),
                func.sum(ScanLog.candidates_found).label("candidates_found"),
                func.sum(ScanLog.filter_passed).label("filter_passed"),
                func.sum(ScanLog.candidates_passed).label("candidates_passed"),
                func.count().label("scan_count"),
                func.max(ScanLog.scanned_at).label("latest_scanned_at"),
            )
            .where(ScanLog.trading_mode == self._trading_mode)
            .group_by(ScanLog.strategy_type)
        )
        if from_dt:
            stmt = stmt.where(ScanLog.scanned_at >= from_dt)
        if to_dt:
            stmt = stmt.where(ScanLog.scanned_at <= to_dt)
        if strategy_types:
            stmt = stmt.where(ScanLog.strategy_type.in_(strategy_types))

        result = await self._db.execute(stmt)
        return result.all()

    async def get_realtime_funnel_summary(
        self,
        from_dt: datetime | None,
        to_dt: datetime | None,
        strategy_types: list[str] | None = None,
    ) -> list:
        """실시간 전략 퍼널 요약 (ScanLog MAX + ScanDetail DISTINCT 집계)"""
        # 1) ScanLog 집계: MAX(total_checked), COUNT(*), MAX(scanned_at)
        log_stmt = (
            select(
                ScanLog.strategy_type,
                func.max(ScanLog.total_checked).label("total_scanned"),
                func.count().label("scan_count"),
                func.max(ScanLog.scanned_at).label("latest_scanned_at"),
            )
            .where(ScanLog.trading_mode == self._trading_mode)
            .group_by(ScanLog.strategy_type)
        )
        if from_dt:
            log_stmt = log_stmt.where(ScanLog.scanned_at >= from_dt)
        if to_dt:
            log_stmt = log_stmt.where(ScanLog.scanned_at <= to_dt)
        if strategy_types:
            log_stmt = log_stmt.where(ScanLog.strategy_type.in_(strategy_types))

        log_result = await self._db.execute(log_stmt)
        log_rows = {row.strategy_type: row for row in log_result.all()}

        # 2) ScanDetail 집계: DISTINCT stock_code per phase category
        filter_phases = ("score_pass", "quality_pass", "ai_pass", "ai_buy", "entry", "entry_approved")
        entry_phases = ("entry", "entry_approved")

        detail_stmt = (
            select(
                ScanDetail.strategy_type,
                func.count(distinct(ScanDetail.stock_code)).label("candidates_found"),
                func.count(distinct(case((ScanDetail.phase.in_(filter_phases), ScanDetail.stock_code)))).label(
                    "filter_passed"
                ),
                func.count(distinct(case((ScanDetail.phase.in_(entry_phases), ScanDetail.stock_code)))).label(
                    "candidates_passed"
                ),
            )
            .where(ScanDetail.trading_mode == self._trading_mode)
            .where(ScanDetail.strategy_type.is_not(None))
            .group_by(ScanDetail.strategy_type)
        )
        if from_dt:
            detail_stmt = detail_stmt.where(ScanDetail.created_at >= from_dt)
        if to_dt:
            detail_stmt = detail_stmt.where(ScanDetail.created_at <= to_dt)
        if strategy_types:
            detail_stmt = detail_stmt.where(ScanDetail.strategy_type.in_(strategy_types))

        detail_result = await self._db.execute(detail_stmt)
        detail_rows = {row.strategy_type: row for row in detail_result.all()}

        # 3) 병합
        all_types = set(log_rows.keys()) | set(detail_rows.keys())
        combined = []
        for st in all_types:
            log = log_rows.get(st)
            detail = detail_rows.get(st)
            combined.append(
                {
                    "strategy_type": st,
                    "total_scanned": log.total_scanned if log else 0,
                    "candidates_found": detail.candidates_found if detail else 0,
                    "filter_passed": detail.filter_passed if detail else 0,
                    "candidates_passed": detail.candidates_passed if detail else 0,
                    "scan_count": log.scan_count if log else 0,
                    "latest_scanned_at": log.latest_scanned_at if log else None,
                }
            )
        return combined

    async def get_strategy_config_map(self) -> dict[str, StrategyConfig]:
        """전략 타입 → StrategyConfig 매핑"""
        configs = (await self._db.execute(select(StrategyConfig))).scalars().all()
        config_map: dict[str, StrategyConfig] = {}
        for c in configs:
            st = c.config.get("strategy_type", "")
            if st:
                config_map[st] = c
        return config_map
