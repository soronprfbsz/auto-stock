from datetime import datetime, timedelta, timezone

from app.worker.trading.strategy.scalping.circuit_breaker import TickCircuitBreaker

KST = timezone(timedelta(hours=9))


class TestTickCircuitBreaker:
    def setup_method(self):
        self.cb = TickCircuitBreaker(reentry_cooldown_sec=60)

    def test_initially_open(self):
        assert self.cb.can_enter("005930") is True

    def test_reentry_cooldown(self):
        now = datetime.now(KST)
        self.cb.record_entry("005930", now)
        assert self.cb.can_enter("005930", now + timedelta(seconds=30)) is False
        assert self.cb.block_reason.startswith("reentry_cooldown")
        assert self.cb.can_enter("005930", now + timedelta(seconds=70)) is True

    def test_different_stock_no_cooldown(self):
        now = datetime.now(KST)
        self.cb.record_entry("005930", now)
        assert self.cb.can_enter("000660", now + timedelta(seconds=1)) is True

    def test_reset_daily_clears_cooldown(self):
        now = datetime.now(KST)
        self.cb.record_entry("005930", now)
        self.cb.reset_daily()
        assert self.cb.can_enter("005930", now + timedelta(seconds=1)) is True

    def test_pnl_metrics_tracked(self):
        self.cb.set_capital_base(1_000_000)
        self.cb.record_pnl(-50_000)
        self.cb.record_loss()
        assert self.cb.daily_pnl == -50_000
        assert self.cb.daily_losses == 1
        assert abs(self.cb.daily_pnl_pct - (-0.05)) < 1e-9
        # halt가 제거됐으므로 누적 손실에도 진입은 계속 가능
        assert self.cb.can_enter("005930") is True
