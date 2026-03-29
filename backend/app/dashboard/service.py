from datetime import datetime, timezone

import redis.asyncio as aioredis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.portfolio.model import Holding
from app.stock.model import WatchedStock
from app.trade.model import Trade


class DashboardService:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def get_summary(self) -> dict:
        # 보유 종목 수
        holding_count = (await self._db.execute(select(func.count()).select_from(Holding))).scalar() or 0

        # 총 투자금 (보유 종목 기준)
        holdings = (await self._db.execute(select(Holding))).scalars().all()
        total_invest = sum(h.total_invest_amount for h in holdings)

        # 오늘 체결된 거래 수
        today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        today_trade_count = (
            await self._db.execute(
                select(func.count())
                .select_from(Trade)
                .where(
                    Trade.created_at >= today_start,
                    Trade.status == "filled",
                )
            )
        ).scalar() or 0

        return {
            "total_asset": total_invest,
            "total_profit_loss": 0,  # 실시간 가격 필요 - 현재 미지원
            "profit_rate": 0.0,
            "holding_count": holding_count,
            "today_trade_count": today_trade_count,
        }

    async def get_engine_status(self) -> dict:
        watched_count = (
            await self._db.execute(select(func.count()).select_from(WatchedStock).where(WatchedStock.is_active))
        ).scalar() or 0

        # Redis에서 엔진 상태 조회
        try:
            redis_client = aioredis.from_url(settings.redis_url, decode_responses=True)
            engine_status = await redis_client.get("engine:status") or "unknown"
            await redis_client.aclose()
        except Exception:
            engine_status = "unknown"

        return {
            "is_data_collector_running": True,  # data-collector는 별도 컨테이너로 항상 실행
            "is_trading_engine_running": engine_status == "running",
            "is_real_mode": settings.kis_is_real,
            "watched_stock_count": watched_count,
        }
