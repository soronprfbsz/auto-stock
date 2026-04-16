from datetime import datetime, timedelta, timezone

from app.worker.trading.strategy.scalping.circuit_breaker import TickCircuitBreaker

KST = timezone(timedelta(hours=9))


class TestTickCircuitBreaker:
    def setup_method(self):
        self.cb = TickCircuitBreaker(max_daily_losses=3, max_daily_entries=5, reentry_cooldown_sec=60)

    def test_initially_open(self):
        assert self.cb.can_enter("005930") is True

    def test_blocks_after_max_losses(self):
        for _ in range(3):
            self.cb.record_loss()
        assert self.cb.can_enter("005930") is False
        assert self.cb.block_reason == "daily_loss_limit"

    def test_blocks_after_max_entries(self):
        for i in range(5):
            self.cb.record_entry(f"code_{i}")
        assert self.cb.can_enter("new_code") is False
        assert self.cb.block_reason == "daily_entry_limit"

    def test_reentry_cooldown(self):
        now = datetime.now(KST)
        self.cb.record_entry("005930", now)
        assert self.cb.can_enter("005930", now + timedelta(seconds=30)) is False
        assert self.cb.block_reason == "reentry_cooldown"
        assert self.cb.can_enter("005930", now + timedelta(seconds=70)) is True

    def test_reset_daily(self):
        for _ in range(3):
            self.cb.record_loss()
        self.cb.reset_daily()
        assert self.cb.can_enter("005930") is True

    def test_different_stock_no_cooldown(self):
        now = datetime.now(KST)
        self.cb.record_entry("005930", now)
        assert self.cb.can_enter("000660", now + timedelta(seconds=1)) is True
