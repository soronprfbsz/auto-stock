"""대시보드 DB 접근"""

from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.portfolio.model import Holding
from app.api.stock.model import WatchedStock
from app.api.trade.model import Trade


class DashboardRepository:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def get_holding_count(self) -> int:
        """보유 종목 수"""
        result = await self._db.execute(select(func.count()).select_from(Holding))
        return result.scalar() or 0

    async def get_total_invest_amount(self) -> int:
        """총 투자금 (보유 종목 기준)"""
        holdings = (await self._db.execute(select(Holding))).scalars().all()
        return sum(h.total_invest_amount for h in holdings)

    async def get_today_trade_count(self) -> int:
        """오늘 체결된 거래 수"""
        today_start = datetime.now(timezone.utc).replace(
            hour=0, minute=0, second=0, microsecond=0,
        )
        result = await self._db.execute(
            select(func.count())
            .select_from(Trade)
            .where(
                Trade.created_at >= today_start,
                Trade.status == "filled",
            )
        )
        return result.scalar() or 0

    async def get_watched_stock_count(self) -> int:
        """활성 감시 종목 수"""
        result = await self._db.execute(
            select(func.count()).select_from(WatchedStock).where(WatchedStock.is_active)
        )
        return result.scalar() or 0
