"""공시 DB 접근"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.disclosure.model import Disclosure
from app.api.setting.model import StrategyConfig


class DisclosureRepository:
    def __init__(self, db: AsyncSession, trading_mode: str = "mock") -> None:
        self._db = db
        self._trading_mode = trading_mode

    async def _get_strategy_config_id(self, strategy_type: str) -> str | None:
        """strategy_type에 해당하는 strategy_config.id 조회"""
        result = await self._db.execute(
            select(StrategyConfig.id).where(
                StrategyConfig.config["strategy_type"].astext == strategy_type,
            )
        )
        row = result.scalar_one_or_none()
        return row

    async def find_paginated(
        self, page: int = 1, per_page: int = 20,
        stock_code: str | None = None,
        scored_only: bool = False,
        strategy_type: str | None = None,
        status: str | None = None,
    ) -> tuple[list[Disclosure], int]:
        """공시 목록 페이징 조회"""
        from sqlalchemy import func

        query = select(Disclosure).where(Disclosure.trading_mode == self._trading_mode)
        count_query = select(func.count()).select_from(Disclosure).where(Disclosure.trading_mode == self._trading_mode)

        if stock_code:
            query = query.where(Disclosure.stock_code == stock_code)
            count_query = count_query.where(Disclosure.stock_code == stock_code)
        if scored_only:
            query = query.where(Disclosure.ai_score.isnot(None))
            count_query = count_query.where(Disclosure.ai_score.isnot(None))

        # 전략별 필터: FK 우선, 폴백으로 report_nm 패턴 (마이그레이션 전 데이터 호환)
        if strategy_type:
            config_id = await self._get_strategy_config_id(strategy_type)
            if config_id:
                if strategy_type == "swing":
                    # 공시 기반: strategy_config_id가 swing이거나 NULL(DART 공시)
                    # 다른 전략 태그가 없는 것만 포함
                    other_ids = []
                    for st in ("swing_rsi_momentum", "closing_price", "breakout"):
                        oid = await self._get_strategy_config_id(st)
                        if oid:
                            other_ids.append(oid)
                    flt = Disclosure.strategy_config_id == config_id
                    if other_ids:
                        flt = flt | (
                            Disclosure.strategy_config_id.is_(None)
                            & Disclosure.strategy_config_id.notin_(other_ids) if False else
                            Disclosure.strategy_config_id.is_(None)
                        )
                    query = query.where(flt)
                    count_query = count_query.where(flt)
                else:
                    query = query.where(Disclosure.strategy_config_id == config_id)
                    count_query = count_query.where(Disclosure.strategy_config_id == config_id)
            else:
                # FK 없는 경우 report_nm 폴백 (마이그레이션 전 데이터)
                tag_map = {
                    "swing_rsi_momentum": "%[RSI모멘텀%",
                    "closing_price": "%[종가베팅%",
                    "breakout": "%[돌파추격%",
                }
                if strategy_type == "swing":
                    for tag in tag_map.values():
                        query = query.where(Disclosure.report_nm.not_like(tag))
                        count_query = count_query.where(Disclosure.report_nm.not_like(tag))
                elif strategy_type in tag_map:
                    query = query.where(Disclosure.report_nm.like(tag_map[strategy_type]))
                    count_query = count_query.where(Disclosure.report_nm.like(tag_map[strategy_type]))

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
