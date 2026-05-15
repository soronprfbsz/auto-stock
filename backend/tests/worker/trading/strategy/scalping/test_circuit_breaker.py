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


class TestMaxDailyEntriesPerStock:
    """종목별 일일 진입 횟수 cap.

    config 의 max_daily_entries_per_stock 가 4 인데 운영에서 동일 종목에 8 회
    진입이 발생한 사건의 회귀 방지. cap=0 은 무제한으로 동작해야 한다.
    """

    def _cb(self, cap: int) -> TickCircuitBreaker:
        cb = TickCircuitBreaker(reentry_cooldown_sec=0)
        cb.configure(max_daily_entries_per_stock=cap)
        return cb

    def test_zero_cap_means_unlimited(self):
        cb = self._cb(0)
        for i in range(10):
            cb.record_entry("005930", datetime.now(KST) + timedelta(seconds=i))
        assert cb.can_enter("005930", datetime.now(KST) + timedelta(seconds=100)) is True

    def test_blocks_after_reaching_cap(self):
        cb = self._cb(4)
        base = datetime.now(KST)
        for i in range(4):
            cb.record_entry("005930", base + timedelta(seconds=i))
        assert cb.can_enter("005930", base + timedelta(seconds=10)) is False
        assert "max_daily_entries" in cb.block_reason

    def test_cap_is_per_stock(self):
        cb = self._cb(2)
        base = datetime.now(KST)
        cb.record_entry("005930", base)
        cb.record_entry("005930", base + timedelta(seconds=1))
        assert cb.can_enter("005930", base + timedelta(seconds=10)) is False
        # 다른 종목은 영향 없음
        assert cb.can_enter("000660", base + timedelta(seconds=10)) is True

    def test_reset_daily_clears_per_stock_counter(self):
        cb = self._cb(2)
        base = datetime.now(KST)
        cb.record_entry("005930", base)
        cb.record_entry("005930", base + timedelta(seconds=1))
        assert cb.can_enter("005930", base + timedelta(seconds=10)) is False
        cb.reset_daily()
        assert cb.can_enter("005930", base + timedelta(seconds=20)) is True
