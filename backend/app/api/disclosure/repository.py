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
        strategy_type: str | None = None,
        status: str | None = None,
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
        if strategy_type == "swing":
            query = query.where(Disclosure.report_nm.not_like("%[RSI모멘텀%"), Disclosure.report_nm.not_like("%[종가베팅%"), Disclosure.report_nm.not_like("%[돌파추격%"))
            count_query = count_query.where(Disclosure.report_nm.not_like("%[RSI모멘텀%"), Disclosure.report_nm.not_like("%[종가베팅%"), Disclosure.report_nm.not_like("%[돌파추격%"))
        elif strategy_type == "swing_rsi_momentum":
            query = query.where(Disclosure.report_nm.like("%[RSI모멘텀%"))
            count_query = count_query.where(Disclosure.report_nm.like("%[RSI모멘텀%"))
        elif strategy_type == "closing_price":
            query = query.where(Disclosure.report_nm.like("%[종가베팅%"))
            count_query = count_query.where(Disclosure.report_nm.like("%[종가베팅%"))
        elif strategy_type == "breakout":
            query = query.where(Disclosure.report_nm.like("%[돌파추격%"))
            count_query = count_query.where(Disclosure.report_nm.like("%[돌파추격%"))
        if status == "actionable":
            query = query.where(Disclosure.is_actionable == True, Disclosure.entered_at.is_(None))  # noqa: E712
            count_query = count_query.where(Disclosure.is_actionable == True, Disclosure.entered_at.is_(None))  # noqa: E712
        elif status == "entered":
            query = query.where(Disclosure.entered_at.isnot(None))
            count_query = count_query.where(Disclosure.entered_at.isnot(None))
        elif status == "excluded":
            query = query.where(Disclosure.is_actionable == False)  # noqa: E712
            count_query = count_query.where(Disclosure.is_actionable == False)  # noqa: E712

        total = (await self._db.execute(count_query)).scalar() or 0
        items = (await self._db.execute(
            query.order_by(Disclosure.created_at.desc())
            .offset((page - 1) * per_page)
            .limit(per_page)
        )).scalars().all()

        return list(items), total
