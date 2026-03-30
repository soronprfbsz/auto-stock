"""대시보드 비즈니스 로직"""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dashboard.repository import DashboardRepository
from app.config import settings


class DashboardService:
    def __init__(self, db: AsyncSession, redis_client: Any = None) -> None:
        self._repo = DashboardRepository(db)
        self._redis = redis_client

    async def get_summary(self) -> dict:
        holding_count = await self._repo.get_holding_count()
        total_invest = await self._repo.get_total_invest_amount()
        trade_counts = await self._repo.get_today_trade_counts()

        # 현재 거래 모드에 맞는 초기자금
        trading_mode = settings.kis_default_mode
        if self._redis:
            try:
                trading_mode = await self._redis.get("system:trading_mode") or settings.kis_default_mode
            except Exception:
                pass
        initial_capital = (
            settings.real_initial_capital if trading_mode == "real"
            else settings.mock_initial_capital
        )

        return {
            "initial_capital": initial_capital,
            "total_asset": total_invest,
            "total_profit_loss": 0,
            "profit_rate": 0.0,
            "holding_count": holding_count,
            "today_trade_count": trade_counts["buy"] + trade_counts["sell"],
            "today_buy_count": trade_counts["buy"],
            "today_sell_count": trade_counts["sell"],
        }

    async def get_engine_status(self) -> dict:
        watched_count = await self._repo.get_watched_stock_count()

        # Redis에서 엔진 상태 조회
        engine_status = "unknown"
        if self._redis:
            try:
                engine_status = await self._redis.get("engine:status") or "unknown"
            except Exception:
                pass

        # Redis에서 거래 모드 조회
        trading_mode = settings.kis_default_mode
        if self._redis:
            try:
                trading_mode = await self._redis.get("system:trading_mode") or settings.kis_default_mode
            except Exception:
                pass

        return {
            "is_data_collector_running": True,  # data-collector는 별도 컨테이너로 항상 실행
            "is_trading_engine_running": engine_status == "running",
            "is_real_mode": trading_mode == "real",
            "trading_mode": trading_mode,
            "watched_stock_count": watched_count,
        }
