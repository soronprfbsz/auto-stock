"""대시보드 비즈니스 로직"""

from typing import Any

from app.config import settings


class DashboardService:
    def __init__(self, redis_client: Any = None) -> None:
        self._redis = redis_client

    async def get_engine_status(self) -> dict:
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
            "is_data_collector_running": True,
            "is_trading_engine_running": engine_status == "running",
            "is_real_mode": trading_mode == "real",
            "trading_mode": trading_mode,
        }
