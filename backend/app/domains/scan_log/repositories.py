"""스크리닝 로그 DB 접근"""

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.utils.strategy_filter import apply_strategy_filter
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
        """전략별 기간 누적 스캔 퍼널 데이터 반환.

        UI 라벨이 "기간 누적"이라 전략별 여러 scan_log를 SUM으로 합산한다.
        latest_scanned_at은 최근 스캔 시각을 타임스탬프 참고용으로 함께 반환.
        (스윙 공시 전략처럼 하루 여러 번 스캔되는 경우 이전 집계 방식은
        가장 최근 1회만 보여줘서 'no_data' 스캔이 찍히면 누적이 0으로 표시되는
        문제가 있었음)
        """
        stmt = (
            select(
                ScanLog.strategy_type,
                func.sum(ScanLog.total_checked).label("total_scanned"),
                func.sum(ScanLog.candidates_found).label("candidates_found"),
                func.sum(ScanLog.filter_passed).label("filter_passed"),
                func.sum(ScanLog.candidates_passed).label("candidates_passed"),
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

    async def get_strategy_config_map(self) -> dict[str, StrategyConfig]:
        """전략 타입 → StrategyConfig 매핑"""
        configs = (await self._db.execute(select(StrategyConfig))).scalars().all()
        config_map: dict[str, StrategyConfig] = {}
        for c in configs:
            st = c.config.get("strategy_type", "")
            if st:
                config_map[st] = c
        return config_map
