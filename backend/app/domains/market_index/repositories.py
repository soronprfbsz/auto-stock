"""시장 지수 일별 시세 리포지토리 — 멱등 upsert·조회."""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.market_index.models import MarketIndexDaily

# upsert 시 갱신 대상 컬럼
_UPDATABLE = ("open_price", "high_price", "low_price", "close_price", "volume", "source")


class MarketIndexRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def upsert_daily(self, rows: list[dict[str, Any]]) -> int:
        """rows를 (index_code, trade_date) 기준으로 멱등 upsert. 반영 건수 반환.

        각 row: index_code, trade_date(date), open_price, high_price, low_price,
        close_price, volume, source. 포스트그레/SQLite 모두 동작하도록 select 후
        update/insert (배치당 수천 행이라 충분).
        """
        if not rows:
            return 0
        codes = {r["index_code"] for r in rows}
        dates = {r["trade_date"] for r in rows}
        result = await self.db.execute(
            select(MarketIndexDaily).where(
                MarketIndexDaily.index_code.in_(codes),
                MarketIndexDaily.trade_date.in_(dates),
            )
        )
        by_key: dict[tuple[str, date], MarketIndexDaily] = {(m.index_code, m.trade_date): m for m in result.scalars()}
        for r in rows:
            existing = by_key.get((r["index_code"], r["trade_date"]))
            if existing is not None:
                for col in _UPDATABLE:
                    setattr(existing, col, r.get(col))
            else:
                self.db.add(MarketIndexDaily(**r))
        await self.db.flush()
        return len(rows)

    async def get_range(self, index_code: str, start: date, end: date) -> list[MarketIndexDaily]:
        result = await self.db.execute(
            select(MarketIndexDaily)
            .where(
                MarketIndexDaily.index_code == index_code,
                MarketIndexDaily.trade_date >= start,
                MarketIndexDaily.trade_date <= end,
            )
            .order_by(MarketIndexDaily.trade_date)
        )
        return list(result.scalars())
