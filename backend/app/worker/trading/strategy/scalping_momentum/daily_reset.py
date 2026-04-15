"""DailyRiskState — 일일/주간 손실 한도 관리 (Redis 백업).

architect §8 + PM G2: 전량 청산 시점에만 record_trade_pnl 1회 호출.
부분 익절(STAGE_1/STAGE_2)은 trade_log 에만 남고 halt 카운터 제외.

Redis 키:
    momentum:risk:daily:{YYYYMMDD}   → {pnl_pct, consecutive_losses, halted}
    momentum:risk:weekly:{YYYY-wNN}  → {pnl_pct, halted}
    momentum:risk:next_day_reduction:{YYYYMMDD} → "1" 이면 다음날 사이즈 절반
"""

from __future__ import annotations

import json
from datetime import datetime

import redis.asyncio as aioredis
import structlog

from app.common.market.timezone import KST

logger = structlog.get_logger()


class DailyRiskState:
    """일일/주간 halt 카운터.

    엔진은 tick 마다 can_enter() 로 진입 가능 여부를 체크하고,
    전량 청산 시점마다 record_trade_pnl(pnl_pct) 로 실현 손익을 반영한다.
    """

    def __init__(
        self,
        redis: aioredis.Redis,
        strategy_type: str = "scalping_momentum",
        daily_loss_halt_pct: float = -0.02,
        consecutive_losses_for_halt: int = 3,
        next_day_size_reduction: float = 0.5,
        weekly_loss_halt_pct: float = -0.05,
    ) -> None:
        self._redis = redis
        self._strategy_type = strategy_type
        self._daily_halt_pct = daily_loss_halt_pct
        self._consec_halt = consecutive_losses_for_halt
        self._next_day_reduction = next_day_size_reduction
        self._weekly_halt_pct = weekly_loss_halt_pct

        self._daily_pnl_pct: float = 0.0
        self._consecutive_losses: int = 0
        self._daily_halted: bool = False
        self._weekly_pnl_pct: float = 0.0
        self._weekly_halted: bool = False
        self._size_reduced_today: bool = False
        self._state_date: str = ""

    # ── Redis 키 ──

    def _today_key(self) -> tuple[str, str]:
        today = datetime.now(KST)
        date_str = today.strftime("%Y%m%d")
        iso_year, iso_week, _ = today.isocalendar()
        week_str = f"{iso_year}-w{iso_week:02d}"
        return date_str, week_str

    def _daily_redis_key(self, date_str: str) -> str:
        return f"momentum:risk:daily:{date_str}"

    def _weekly_redis_key(self, week_str: str) -> str:
        return f"momentum:risk:weekly:{week_str}"

    def _next_day_reduction_key(self, date_str: str) -> str:
        return f"momentum:risk:next_day_reduction:{date_str}"

    # ── 로드 / 플러시 ──

    async def load(self) -> None:
        """Redis 에서 현재 일/주 상태 로드. 자정 롤오버 자동 처리."""
        date_str, week_str = self._today_key()
        self._state_date = date_str

        daily_raw = await self._redis.get(self._daily_redis_key(date_str))
        if daily_raw:
            try:
                data = json.loads(daily_raw)
                self._daily_pnl_pct = float(data.get("pnl_pct", 0.0))
                self._consecutive_losses = int(data.get("consecutive_losses", 0))
                self._daily_halted = bool(data.get("halted", False))
            except (ValueError, TypeError):
                logger.warning("daily risk state 파싱 실패, 초기화", raw=daily_raw)
                self._daily_pnl_pct = 0.0
                self._consecutive_losses = 0
                self._daily_halted = False
        else:
            self._daily_pnl_pct = 0.0
            self._consecutive_losses = 0
            self._daily_halted = False

        weekly_raw = await self._redis.get(self._weekly_redis_key(week_str))
        if weekly_raw:
            try:
                data = json.loads(weekly_raw)
                self._weekly_pnl_pct = float(data.get("pnl_pct", 0.0))
                self._weekly_halted = bool(data.get("halted", False))
            except (ValueError, TypeError):
                self._weekly_pnl_pct = 0.0
                self._weekly_halted = False
        else:
            self._weekly_pnl_pct = 0.0
            self._weekly_halted = False

        # 전날 halt 여파로 사이즈 축소
        reduction_raw = await self._redis.get(self._next_day_reduction_key(date_str))
        self._size_reduced_today = reduction_raw == b"1" or reduction_raw == "1"

        logger.info(
            "DailyRiskState 로드",
            date=date_str,
            week=week_str,
            daily_pnl=f"{self._daily_pnl_pct:.2%}",
            consec=self._consecutive_losses,
            halted=self._daily_halted,
            weekly_halted=self._weekly_halted,
            size_reduced=self._size_reduced_today,
        )

    async def flush(self) -> None:
        """현재 상태를 Redis 에 저장 (TTL 7일 / 4주)."""
        date_str, week_str = self._today_key()
        daily_data = json.dumps(
            {
                "pnl_pct": self._daily_pnl_pct,
                "consecutive_losses": self._consecutive_losses,
                "halted": self._daily_halted,
            }
        )
        weekly_data = json.dumps({"pnl_pct": self._weekly_pnl_pct, "halted": self._weekly_halted})
        await self._redis.set(self._daily_redis_key(date_str), daily_data, ex=7 * 24 * 3600)
        await self._redis.set(self._weekly_redis_key(week_str), weekly_data, ex=4 * 7 * 24 * 3600)

    # ── 기록 / 조회 ──

    async def record_trade_pnl(self, pnl_pct: float) -> None:
        """PM G2: 전량 청산 시점에만 호출. 실현 손익 pnl_pct 누적."""
        # 자정 롤오버: 날짜가 바뀌었으면 load() 다시
        current_date, _ = self._today_key()
        if current_date != self._state_date:
            await self.load()

        self._daily_pnl_pct += pnl_pct
        self._weekly_pnl_pct += pnl_pct

        if pnl_pct < 0:
            self._consecutive_losses += 1
        else:
            self._consecutive_losses = 0

        # halt 판정
        if self._daily_pnl_pct <= self._daily_halt_pct:
            self._daily_halted = True
            # 다음날 사이즈 축소 예약
            tomorrow_key = self._next_day_reduction_key(datetime.now(KST).strftime("%Y%m%d"))
            await self._redis.set(tomorrow_key, "1", ex=2 * 24 * 3600)

        if self._consecutive_losses >= self._consec_halt:
            self._daily_halted = True

        if self._weekly_pnl_pct <= self._weekly_halt_pct:
            self._weekly_halted = True

        await self.flush()
        logger.info(
            "scalping_momentum 전량 청산 pnl 기록",
            pnl=f"{pnl_pct:.2%}",
            daily=f"{self._daily_pnl_pct:.2%}",
            consec=self._consecutive_losses,
            halted=self._daily_halted,
            weekly_halted=self._weekly_halted,
        )

    async def can_enter(self) -> tuple[bool, str]:
        """진입 가능 여부. (허용, 사유)."""
        current_date, _ = self._today_key()
        if current_date != self._state_date:
            await self.load()

        if self._weekly_halted:
            return False, "weekly_halt"
        if self._daily_halted:
            return False, "daily_halt"
        return True, "ok"

    def current_size_multiplier(self) -> float:
        """전날 halt 여파로 사이즈 축소 중이면 0.5, 아니면 1.0."""
        return self._next_day_reduction if self._size_reduced_today else 1.0
