"""대시보드 DB 접근"""

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.portfolio.model import Holding
from app.api.stock.model import WatchedStock
from app.api.trade.model import Trade

# KST = UTC+9
_KST = timezone(timedelta(hours=9))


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

    @staticmethod
    def _today_start_utc() -> datetime:
        """KST 기준 오늘 자정을 UTC로 반환"""
        now_kst = datetime.now(_KST)
        today_kst_midnight = now_kst.replace(hour=0, minute=0, second=0, microsecond=0)
        return today_kst_midnight.astimezone(timezone.utc)

    async def get_today_trade_counts(self) -> dict[str, int]:
        """오늘 체결된 매수/매도 거래 수 (KST 기준)"""
        today_start = self._today_start_utc()
        result = await self._db.execute(
            select(Trade.side, func.count())
            .where(
                Trade.created_at >= today_start,
                Trade.status == "filled",
            )
            .group_by(Trade.side)
        )
        counts = {"buy": 0, "sell": 0}
        for side, cnt in result.all():
            if side in counts:
                counts[side] = cnt
        return counts

    async def get_watched_stock_count(self) -> int:
        """활성 감시 종목 수"""
        result = await self._db.execute(
            select(func.count()).select_from(WatchedStock).where(WatchedStock.is_active)
        )
        return result.scalar() or 0
