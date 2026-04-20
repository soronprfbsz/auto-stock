"""틱 기반 스캘핑 — 진입 제어 + 실현 PnL 계측.

연속 매매 중단 기능(일일 손실/진입 횟수/PnL% 한도)은 제거했다. 설정 UI에
노출되지 않아 사일런트 halt를 일으키고, 테스트 목적("손실이 나더라도
계속 거래하여 데이터 수집") 과 충돌했다.

남은 역할:
  - 종목별 재진입 cooldown (동일 종목 난사 방지)
  - 일일 실현 PnL 누적(메트릭/UI용)
"""

from __future__ import annotations

from datetime import datetime, timedelta

from app.common.market.timezone import KST


class TickCircuitBreaker:
    """종목별 재진입 cooldown + 일일 PnL 메트릭."""

    def __init__(
        self,
        reentry_cooldown_sec: float = 30,
    ) -> None:
        self._cooldown = timedelta(seconds=reentry_cooldown_sec)
        self._daily_losses: int = 0
        self._daily_entries: int = 0
        self._daily_pnl: float = 0.0
        self._daily_capital_base: float = 0.0
        self._last_entry_ts: dict[str, datetime] = {}
        self.block_reason: str = ""

    def set_capital_base(self, capital: float) -> None:
        """당일 시작 자본 설정 (PnL% 계산/로그용)."""
        if capital > 0:
            self._daily_capital_base = capital

    def can_enter(self, stock_code: str, now: datetime | None = None) -> bool:
        self.block_reason = ""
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
        """실현 손익 금액 누적 (메트릭용)."""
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
