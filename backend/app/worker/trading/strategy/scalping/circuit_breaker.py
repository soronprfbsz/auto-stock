"""틱 기반 스캘핑 — 회로차단기."""

from __future__ import annotations

from datetime import datetime, timedelta

from app.common.market.timezone import KST


class TickCircuitBreaker:
    def __init__(
        self, max_daily_losses: int = 99, max_daily_entries: int = 9999, reentry_cooldown_sec: float = 300
    ) -> None:
        self._max_losses = max_daily_losses
        self._max_entries = max_daily_entries
        self._cooldown = timedelta(seconds=reentry_cooldown_sec)
        self._daily_losses: int = 0
        self._daily_entries: int = 0
        self._last_entry_ts: dict[str, datetime] = {}
        self.block_reason: str = ""

    def can_enter(self, stock_code: str, now: datetime | None = None) -> bool:
        self.block_reason = ""
        if self._daily_losses >= self._max_losses:
            self.block_reason = "daily_loss_limit"
            return False
        if self._daily_entries >= self._max_entries:
            self.block_reason = "daily_entry_limit"
            return False
        if now is None:
            now = datetime.now(KST)
        last = self._last_entry_ts.get(stock_code)
        if last and (now - last) < self._cooldown:
            self.block_reason = "reentry_cooldown"
            return False
        return True

    def record_entry(self, stock_code: str, now: datetime | None = None) -> None:
        self._daily_entries += 1
        self._last_entry_ts[stock_code] = now or datetime.now(KST)

    def record_loss(self) -> None:
        self._daily_losses += 1

    def reset_daily(self) -> None:
        self._daily_losses = 0
        self._daily_entries = 0
        self._last_entry_ts.clear()
        self.block_reason = ""

    @property
    def daily_losses(self) -> int:
        return self._daily_losses

    @property
    def daily_entries(self) -> int:
        return self._daily_entries
