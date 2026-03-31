"""대시보드 DB 접근"""

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.trade.model import Trade

# KST = UTC+9
_KST = timezone(timedelta(hours=9))


class DashboardRepository:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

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
