from sqlalchemy.ext.asyncio import AsyncSession

from app.common.exceptions import NotFoundError
from app.domains.ai_log.models import AiDecision
from app.domains.ai_log.repositories import AiLogRepository


class AiLogService:
    def __init__(self, db: AsyncSession, trading_mode: str = "mock") -> None:
        self._repo = AiLogRepository(db, trading_mode=trading_mode)

    async def get_paginated(
        self, page: int = 1, per_page: int = 20,
        stock_code: str | None = None, strategy_type: str | None = None,
        from_dt=None, to_dt=None,
    ) -> tuple[list[AiDecision], int]:
        return await self._repo.find_paginated(
            page, per_page, stock_code, strategy_type, from_dt, to_dt,
        )

    async def get_by_id(self, decision_id: str) -> AiDecision:
        decision = await self._repo.find_by_id(decision_id)
        if not decision:
            raise NotFoundError("AI 판단 로그를 찾을 수 없습니다.")
        return decision
