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

    async def get_strategy_config_map(self) -> dict[str, StrategyConfig]:
        """전략 타입 → StrategyConfig 매핑"""
        configs = (await self._db.execute(select(StrategyConfig))).scalars().all()
        config_map: dict[str, StrategyConfig] = {}
        for c in configs:
            st = c.config.get("strategy_type", "")
            if st:
                config_map[st] = c
        return config_map
