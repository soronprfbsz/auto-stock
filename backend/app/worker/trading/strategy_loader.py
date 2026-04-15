"""활성 전략 config 로드 + Redis Pub/Sub reload watcher.

multi_engine.py에서 분리.
"""

from __future__ import annotations

import asyncio

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.setting.repositories import SettingRepository

logger = structlog.get_logger()

RELOAD_CHANNEL = "engine:reload"


class StrategyLoader:
    """활성 전략 config를 로드하고, Redis Pub/Sub 리로드 신호를 감지한다."""

    def __init__(self, db: AsyncSession, redis_client) -> None:
        self._db = db
        self._redis = redis_client
        self.reload_requested = False

    async def load_active_configs(self):
        """활성 전략 설정 목록을 조회한다."""
        repo = SettingRepository(self._db)
        return await repo.find_active_strategy_configs("strategy")

    @staticmethod
    def compute_allocations(active_configs) -> dict[str, float]:
        """전략별 자금 배분 비율을 계산한다."""
        allocations: dict[str, float] = {}
        fallback = 1.0 / len(active_configs) if active_configs else 0
        for cfg in active_configs:
            st = cfg.config.get("strategy_type", "swing")
            allocations[st] = cfg.config.get("capital_allocation_pct", fallback)
        return allocations

    async def watch_reload(self) -> None:
        """Redis Pub/Sub으로 reload 신호를 대기."""
        pubsub = self._redis.pubsub()
        await pubsub.subscribe(RELOAD_CHANNEL)
        try:
            async for message in pubsub.listen():
                if message["type"] == "message":
                    logger.info("전략 리로드 신호 수신", data=message["data"])
                    self.reload_requested = True
                    return
        except asyncio.CancelledError:
            pass
        finally:
            await pubsub.unsubscribe(RELOAD_CHANNEL)
            await pubsub.aclose()
