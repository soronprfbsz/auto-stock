"""공시 DB 접근"""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.utils.strategy_filter import parse_strategy_types
from app.domains.disclosure.models import Disclosure
from app.domains.setting.models import StrategyConfig


class DisclosureRepository:
    def __init__(self, db: AsyncSession, trading_mode: str = "mock") -> None:
        self._db = db
        self._trading_mode = trading_mode

    async def _get_strategy_config_id(self, strategy_type: str) -> str | None:
        """strategy_type에 해당하는 strategy_config.id 조회"""
        from sqlalchemy import String, cast

        result = await self._db.execute(
            select(StrategyConfig.id).where(
                cast(StrategyConfig.config["strategy_type"], String) == strategy_type,
            )
        )
        row = result.scalar_one_or_none()
        return row

    async def find_paginated(
        self,
        page: int = 1,
        per_page: int = 20,
        stock_code: str | None = None,
        scored_only: bool = False,
        strategy_type: str | None = None,
        status: str | None = None,
        date_from=None,
        date_to=None,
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

        # 전략별 필터: strategy_config_id FK 기반 (다중 전략 지원)
        types = parse_strategy_types(strategy_type)
        if types:
            config_ids = []
            for st in types:
                cid = await self._get_strategy_config_id(st)
                if cid:
                    config_ids.append(cid)
            if config_ids:
                from sqlalchemy import or_

                # swing이 포함된 경우: NULL(DART 공시)도 포함
                if "swing" in types:
                    flt = or_(
                        Disclosure.strategy_config_id.in_(config_ids),
                        Disclosure.strategy_config_id.is_(None),
                    )
                else:
                    flt = Disclosure.strategy_config_id.in_(config_ids)
                query = query.where(flt)
                count_query = count_query.where(flt)

        if date_from is not None:
            query = query.where(Disclosure.created_at >= date_from)
            count_query = count_query.where(Disclosure.created_at >= date_from)
        if date_to is not None:
            query = query.where(Disclosure.created_at <= date_to)
            count_query = count_query.where(Disclosure.created_at <= date_to)

        if status == "actionable":
            query = query.where(Disclosure.is_actionable == True, Disclosure.entered_at.is_(None))  # noqa: E712
            count_query = count_query.where(Disclosure.is_actionable == True, Disclosure.entered_at.is_(None))  # noqa: E712
        elif status == "entered":
            query = query.where(Disclosure.entered_at.isnot(None))
            count_query = count_query.where(Disclosure.entered_at.isnot(None))
        elif status == "excluded":
            query = query.where(Disclosure.is_actionable == False)  # noqa: E712
            count_query = count_query.where(Disclosure.is_actionable == False)  # noqa: E712
        elif status is None:
            from datetime import datetime, time

            from sqlalchemy import or_

            today_start = datetime.combine(datetime.now().date(), time.min)
            default_filter = or_(
                Disclosure.is_actionable == True,  # noqa: E712
                Disclosure.entered_at >= today_start,
            )
            query = query.where(default_filter)
            count_query = count_query.where(default_filter)

        total = (await self._db.execute(count_query)).scalar() or 0
        items = (
            (
                await self._db.execute(
                    query.order_by(Disclosure.created_at.desc()).offset((page - 1) * per_page).limit(per_page)
                )
            )
            .scalars()
            .all()
        )

        return list(items), total

    async def find_latest_by_stock_codes(
        self,
        stock_codes: set[str],
        before: datetime | None = None,
    ) -> dict[str, Disclosure]:
        """종목코드 셋에 대해 가장 최근 Disclosure 1건씩 반환 (stock_code → Disclosure)."""
        if not stock_codes:
            return {}

        query = (
            select(Disclosure)
            .where(
                Disclosure.stock_code.in_(stock_codes),
                Disclosure.trading_mode == self._trading_mode,
            )
            .order_by(Disclosure.created_at.desc())
        )
        if before is not None:
            query = query.where(Disclosure.created_at <= before)

        rows = (await self._db.execute(query)).scalars().all()
        latest: dict[str, Disclosure] = {}
        for d in rows:
            if d.stock_code not in latest:
                latest[d.stock_code] = d
        return latest
