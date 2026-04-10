from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.utils.strategy_filter import apply_strategy_filter
from app.domains.ai_log.models import AiDecision


class AiLogRepository:
    def __init__(self, db: AsyncSession, trading_mode: str = "mock") -> None:
        self._db = db
        self._trading_mode = trading_mode

    async def find_paginated(
        self, page: int = 1, per_page: int = 20,
        stock_code: str | None = None, strategy_type: str | None = None,
        from_dt=None, to_dt=None,
    ) -> tuple[list[AiDecision], int]:
        mode_filter = AiDecision.trading_mode == self._trading_mode
        count_query = select(func.count()).select_from(AiDecision).where(mode_filter)
        query = select(AiDecision).where(mode_filter).order_by(AiDecision.decided_at.desc())

        if stock_code:
            count_query = count_query.where(AiDecision.stock_code == stock_code)
            query = query.where(AiDecision.stock_code == stock_code)
        query = apply_strategy_filter(query, AiDecision.strategy_type, strategy_type)
        count_query = apply_strategy_filter(count_query, AiDecision.strategy_type, strategy_type)
        if from_dt:
            query = query.where(AiDecision.decided_at >= from_dt)
            count_query = count_query.where(AiDecision.decided_at >= from_dt)
        if to_dt:
            query = query.where(AiDecision.decided_at < to_dt)
            count_query = count_query.where(AiDecision.decided_at < to_dt)

        total = (await self._db.execute(count_query)).scalar() or 0
        query = query.offset((page - 1) * per_page).limit(per_page)
        result = await self._db.execute(query)
        return list(result.scalars().all()), total

    async def find_by_id(self, decision_id: str) -> AiDecision | None:
        result = await self._db.execute(
            select(AiDecision).where(AiDecision.id == decision_id, AiDecision.trading_mode == self._trading_mode)
        )
        return result.scalar_one_or_none()
