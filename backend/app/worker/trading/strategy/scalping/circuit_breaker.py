"""틱 기반 스캘핑 — 회로차단기."""

from __future__ import annotations

from datetime import datetime, timedelta

from app.common.market.timezone import KST


class TickCircuitBreaker:
    """일일 손절/진입 횟수 + PnL% 기반 회로차단기.

    마하세븐 원칙: -3% 손실 시 당일 매매 중단, +3% 수익 시에도 중단("먹으면 튀어라").
    """

    def __init__(
        self,
        max_daily_losses: int = 99,
        max_daily_entries: int = 9999,
        reentry_cooldown_sec: float = 300,
        max_daily_loss_pct: float = -0.03,
        max_daily_profit_pct: float = 0.03,
    ) -> None:
        self._max_losses = max_daily_losses
        self._max_entries = max_daily_entries
        self._cooldown = timedelta(seconds=reentry_cooldown_sec)
        self._max_daily_loss_pct = max_daily_loss_pct
        self._max_daily_profit_pct = max_daily_profit_pct
        self._daily_losses: int = 0
        self._daily_entries: int = 0
        self._daily_pnl: float = 0.0  # 누적 실현 PnL (금액)
        self._daily_capital_base: float = 0.0  # 당일 시작 자본 (PnL% 계산용)
        self._last_entry_ts: dict[str, datetime] = {}
        self.block_reason: str = ""

    def set_capital_base(self, capital: float) -> None:
        """당일 시작 자본 설정 (엔진 시작 시 1회 호출)."""
        if capital > 0:
            self._daily_capital_base = capital

    def can_enter(self, stock_code: str, now: datetime | None = None) -> bool:
        self.block_reason = ""
        if self._daily_losses >= self._max_losses:
            self.block_reason = "daily_loss_limit"
            return False
        if self._daily_entries >= self._max_entries:
            self.block_reason = "daily_entry_limit"
            return False
        # 일일 PnL% 한도 (마하세븐: -3% 손실 시 중단)
        if self._daily_capital_base > 0:
            pnl_pct = self._daily_pnl / self._daily_capital_base
            if pnl_pct <= self._max_daily_loss_pct:
                self.block_reason = f"daily_pnl_loss({pnl_pct:.1%})"
                return False
            if pnl_pct >= self._max_daily_profit_pct:
                self.block_reason = f"daily_pnl_profit({pnl_pct:.1%})"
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

    def record_pnl(self, amount: float) -> None:
        """실현 손익 금액 누적."""
        self._daily_pnl += amount

    def reset_daily(self) -> None:
        self._daily_losses = 0
        self._daily_entries = 0
        self._daily_pnl = 0.0
        self._last_entry_ts.clear()
        self.block_reason = ""

    @property
    def daily_losses(self) -> int:
        return self._daily_losses

    @property
    def daily_entries(self) -> int:
        return self._daily_entries

    @property
    def daily_pnl(self) -> float:
        return self._daily_pnl

    @property
    def daily_pnl_pct(self) -> float:
        if self._daily_capital_base <= 0:
            return 0.0
        return self._daily_pnl / self._daily_capital_base
