"""공시 DB 접근"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.disclosure.model import Disclosure


class DisclosureRepository:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def find_paginated(
        self, page: int = 1, per_page: int = 20,
        stock_code: str | None = None,
        scored_only: bool = False,
    ) -> tuple[list[Disclosure], int]:
        """공시 목록 페이징 조회"""
        from sqlalchemy import func

        query = select(Disclosure)
        count_query = select(func.count()).select_from(Disclosure)

        if stock_code:
            query = query.where(Disclosure.stock_code == stock_code)
            count_query = count_query.where(Disclosure.stock_code == stock_code)
        if scored_only:
            query = query.where(Disclosure.ai_score.isnot(None))
            count_query = count_query.where(Disclosure.ai_score.isnot(None))

        total = (await self._db.execute(count_query)).scalar() or 0
        items = (await self._db.execute(
            query.order_by(Disclosure.created_at.desc())
            .offset((page - 1) * per_page)
            .limit(per_page)
        )).scalars().all()

        return list(items), total
