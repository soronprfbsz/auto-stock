from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.portfolio.model import Holding
from app.trade.model import Trade
from app.stock.model import WatchedStock
from app.config import settings


class DashboardService:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def get_summary(self) -> dict:
        holding_count = (await self._db.execute(select(func.count()).select_from(Holding))).scalar() or 0
        return {
            "total_asset": 0,
            "total_profit_loss": 0,
            "profit_rate": 0.0,
            "holding_count": holding_count,
            "today_trade_count": 0,
        }

    async def get_engine_status(self) -> dict:
        watched_count = (await self._db.execute(
            select(func.count()).select_from(WatchedStock).where(WatchedStock.is_active == True)
        )).scalar() or 0
        return {
            "is_data_collector_running": False,
            "is_trading_engine_running": False,
            "is_real_mode": settings.kis_is_real,
            "watched_stock_count": watched_count,
        }
