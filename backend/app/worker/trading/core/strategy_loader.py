"""활성 전략 config 로드 + Redis Pub/Sub reload watcher.

multi_engine.py에서 분리.
"""

from __future__ import annotations

import asyncio
import contextlib

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.setting.repositories import SettingRepository

logger = structlog.get_logger()

RELOAD_CHANNEL = "engine:reload"


class StrategyLoader:
    """활성 전략 config를 로드하고, Redis Pub/Sub 리로드 신호를 감지한다."""

    # watch_reload 폴링/재구독 파라미터.
    # get_message는 timeout마다 깨어나 redis-py health_check_interval ping이
    # 동작할 기회를 주고, 끊김(half-open 포함)이 감지되면 재구독한다.
    _RELOAD_POLL_TIMEOUT_SEC = 5.0
    _RELOAD_BACKOFF_MIN_SEC = 1.0
    _RELOAD_BACKOFF_MAX_SEC = 30.0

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
        """Redis Pub/Sub으로 reload 신호를 대기 (끊김 자가복구).

        과거 ``pubsub.listen()`` (block=True) 단일 구독은 두 가지로 좀비가 됐다:
        (1) ``CancelledError`` 외의 예외(ConnectionError 등)가 나면 task가 죽고,
            오케스트레이터가 이를 reload로 오인하지 못해 워처 없이 무한 가동.
        (2) TCP half-open 시 죽은 소켓에서 무기한 block → Redis는 좀비 구독자에
            publish하므로 신호가 영영 도달하지 않음.

        이를 막기 위해 ``get_message(timeout=...)`` 폴링 + 재구독 루프로 바꾼다.
        실제 reload 신호를 받거나 task가 cancel될 때만 종료하고, 그 외의 모든
        끊김은 백오프 후 재구독한다. half-open 감지는 클라이언트의
        ``socket_keepalive`` + ``health_check_interval`` 설정이 담당한다(main.py).
        """
        backoff = self._RELOAD_BACKOFF_MIN_SEC
        try:
            while not self.reload_requested:
                pubsub = self._redis.pubsub()
                try:
                    await pubsub.subscribe(RELOAD_CHANNEL)
                    backoff = self._RELOAD_BACKOFF_MIN_SEC  # 구독 성공 → 백오프 초기화
                    while True:
                        message = await pubsub.get_message(
                            ignore_subscribe_messages=True,
                            timeout=self._RELOAD_POLL_TIMEOUT_SEC,
                        )
                        if message is None:
                            continue  # idle — health_check ping이 동작할 기회
                        if message.get("type") == "message":
                            logger.info("전략 리로드 신호 수신", data=message["data"])
                            self.reload_requested = True
                            break
                except Exception as exc:  # noqa: BLE001 — 모든 끊김을 재구독으로 흡수
                    logger.warning(
                        "리로드 구독 끊김 — 재구독 시도",
                        error=str(exc),
                        backoff_sec=round(backoff, 1),
                    )
                    await asyncio.sleep(backoff)
                    backoff = min(backoff * 2, self._RELOAD_BACKOFF_MAX_SEC)
                finally:
                    with contextlib.suppress(Exception):
                        await pubsub.unsubscribe(RELOAD_CHANNEL)
                        await pubsub.aclose()
        except asyncio.CancelledError:
            pass
