"""틱 기반 스캘핑 — 진입 제어 + 실현 PnL 계측.

- 일일 전체 halt는 제거(설정 UI 미노출 + 테스트 목적과 충돌).
- 종목별 재진입 cooldown: 동일 종목 짧은 간격 난사 방지.
- 종목별 연속 손절 블랙리스트 (P0): 같은 종목에서 N회 연속 손절 시
  당일 해당 종목 영구 차단(수익 발생 시 카운터 리셋). 마하세븐식
  "꺾인 종목은 다시 안 본다" 원칙 구현.
- 일일 PnL/손실 카운터 유지 (메트릭/UI용).
"""

from __future__ import annotations

from datetime import datetime, timedelta

from app.common.market.timezone import KST


class TickCircuitBreaker:
    """종목별 재진입 cooldown + 연속 손절 블랙리스트 + 일일 PnL 메트릭."""

    def __init__(
        self,
        reentry_cooldown_sec: float = 30,
        max_consecutive_losses_per_stock: int = 2,
    ) -> None:
        self._cooldown = timedelta(seconds=reentry_cooldown_sec)
        self._max_consecutive_losses_per_stock = max_consecutive_losses_per_stock
        self._daily_losses: int = 0
        self._daily_entries: int = 0
        self._daily_pnl: float = 0.0
        self._daily_capital_base: float = 0.0
        self._last_entry_ts: dict[str, datetime] = {}
        # 종목별 연속 손절 카운터 (수익 발생 시 리셋)
        self._stock_loss_streak: dict[str, int] = {}
        # 당일 영구 차단 종목 집합
        self._stock_blacklist: set[str] = set()
        self.block_reason: str = ""

    def set_capital_base(self, capital: float) -> None:
        """당일 시작 자본 설정 (PnL% 계산/로그용)."""
        if capital > 0:
            self._daily_capital_base = capital

    def configure(
        self,
        *,
        reentry_cooldown_sec: float | None = None,
        max_consecutive_losses_per_stock: int | None = None,
    ) -> None:
        """런타임 파라미터 갱신 (DB 설정 주입)."""
        if reentry_cooldown_sec is not None:
            self._cooldown = timedelta(seconds=float(reentry_cooldown_sec))
        if max_consecutive_losses_per_stock is not None:
            self._max_consecutive_losses_per_stock = int(max_consecutive_losses_per_stock)

    def can_enter(self, stock_code: str, now: datetime | None = None) -> bool:
        self.block_reason = ""
        if stock_code in self._stock_blacklist:
            streak = self._stock_loss_streak.get(stock_code, 0)
            self.block_reason = f"stock_loss_streak({streak}회)"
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

    def record_loss(self, stock_code: str | None = None) -> None:
        """손절 기록. stock_code 제공 시 종목별 연속 카운터 증가하고
        임계 도달 시 당일 블랙리스트에 추가."""
        self._daily_losses += 1
        if stock_code:
            count = self._stock_loss_streak.get(stock_code, 0) + 1
            self._stock_loss_streak[stock_code] = count
            if count >= self._max_consecutive_losses_per_stock:
                self._stock_blacklist.add(stock_code)

    def record_profit(self, stock_code: str) -> None:
        """수익 시 해당 종목 연속 손실 카운터 리셋 (블랙리스트는 유지 — 당일 영구)."""
        self._stock_loss_streak.pop(stock_code, None)

    def is_stock_blacklisted(self, stock_code: str) -> bool:
        return stock_code in self._stock_blacklist

    def blacklist_snapshot(self) -> list[dict]:
        """연속 손절로 차단된 종목 목록 (UI/모니터링용)."""
        return [
            {"stock_code": code, "loss_count": self._stock_loss_streak.get(code, 0)}
            for code in sorted(self._stock_blacklist)
        ]

    def loss_streak_snapshot(self) -> list[dict]:
        """차단까지 이르지는 않았지만 연속 손절 중인 종목 (≥1회)."""
        return [
            {"stock_code": code, "loss_count": count}
            for code, count in sorted(self._stock_loss_streak.items())
            if count > 0 and code not in self._stock_blacklist
        ]

    def record_pnl(self, amount: float) -> None:
        """실현 손익 금액 누적 (메트릭용)."""
        self._daily_pnl += amount

    def reset_daily(self) -> None:
        self._daily_losses = 0
        self._daily_entries = 0
        self._daily_pnl = 0.0
        self._last_entry_ts.clear()
        self._stock_loss_streak.clear()
        self._stock_blacklist.clear()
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
