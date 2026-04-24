from datetime import datetime, timedelta, timezone

from app.worker.trading.strategy.scalping.tick_exit_rules import TickExitRules


KST = timezone(timedelta(hours=9))


class TestTickExitRules:
    def setup_method(self):
        self.rules = TickExitRules()

    def test_register_and_check_no_exit_within_time(self):
        now = datetime.now(KST)
        self.rules.register_entry("005930", "tick_impulse", 10000, now)
        signal = self.rules.check_exit("005930", 10050, now + timedelta(seconds=30))
        assert signal is None

    def test_stop_loss_triggers(self):
        now = datetime.now(KST)
        self.rules.register_entry("005930", "tick_impulse", 10000, now)
        # tick_impulse sl=-1.0% (마하세븐 원칙) → 9900 이하에서 발동
        signal = self.rules.check_exit("005930", 9890, now + timedelta(seconds=10))
        assert signal is not None
        assert signal.reason == "tick_stop_loss"
        assert signal.sell_ratio == 1.0

    def test_take_profit_triggers(self):
        now = datetime.now(KST)
        self.rules.register_entry("005930", "tick_impulse", 10000, now)
        # tick_impulse tp=+2.0% (R:R 2:1) → 10200 초과에서 발동
        signal = self.rules.check_exit("005930", 10210, now + timedelta(seconds=30))
        assert signal is not None
        assert signal.reason == "tick_take_profit"

    def test_timeout_triggers(self):
        now = datetime.now(KST)
        self.rules.register_entry("005930", "tick_impulse", 10000, now)
        signal = self.rules.check_exit("005930", 10010, now + timedelta(seconds=200))
        assert signal is not None
        assert signal.reason == "tick_time_exit"

    def test_orderbook_imbalance_stops(self):
        now = datetime.now(KST)
        self.rules.register_entry("005930", "orderbook_imbalance", 10000, now)
        # imbalance sl=-0.6% → 9940 이하에서 발동
        signal = self.rules.check_exit("005930", 9930, now + timedelta(seconds=5))
        assert signal is not None
        assert signal.reason == "tick_stop_loss"

    def test_momentum_wider_stops(self):
        now = datetime.now(KST)
        self.rules.register_entry("005930", "momentum_breakout", 10000, now)
        signal = self.rules.check_exit("005930", 9970, now + timedelta(seconds=30))
        assert signal is None

    def test_unregister_clears_state(self):
        now = datetime.now(KST)
        self.rules.register_entry("005930", "tick_impulse", 10000, now)
        self.rules.unregister("005930")
        assert self.rules.check_exit("005930", 9000, now) is None

    def test_reset_daily_clears_all(self):
        now = datetime.now(KST)
        self.rules.register_entry("005930", "tick_impulse", 10000, now)
        self.rules.register_entry("000660", "momentum_breakout", 50000, now)
        self.rules.reset_daily()
        assert self.rules.check_exit("005930", 0, now) is None
        assert self.rules.check_exit("000660", 0, now) is None

    def test_has_entry_returns_false_when_not_registered(self):
        assert self.rules.has_entry("005930") is False

    def test_has_entry_returns_true_after_register(self):
        now = datetime.now(KST)
        self.rules.register_entry("005930", "tick_impulse", 10000, now)
        assert self.rules.has_entry("005930") is True

    def test_has_entry_returns_false_after_unregister(self):
        now = datetime.now(KST)
        self.rules.register_entry("005930", "tick_impulse", 10000, now)
        self.rules.unregister("005930")
        assert self.rules.has_entry("005930") is False

    def test_tick_impulse_boundary_tp_2pct_sl_neg1pct(self):
        """A안: tick_impulse TP=+2.0%, SL=-1.0% 경계 확인.

        이전 설정(TP +1.4%, SL -0.7%)에서는 실패해야 하는 임계값들.
        """
        now = datetime.now(KST)
        self.rules.register_entry("005930", "tick_impulse", 10000, now)
        t = now + timedelta(seconds=30)

        # +1.5% = 10150 → 이전 설정이면 TP 발동, 새 설정이면 미발동
        assert self.rules.check_exit("005930", 10150, t) is None
        # +2.01% = 10201 → 새 설정에서만 TP 발동
        sig = self.rules.check_exit("005930", 10201, t)
        assert sig is not None and sig.reason == "tick_take_profit"

        # -0.8% = 9920 → 이전 설정이면 SL 발동, 새 설정이면 미발동
        assert self.rules.check_exit("005930", 9920, t) is None
        # -1.01% = 9899 → 새 설정에서만 SL 발동
        sig2 = self.rules.check_exit("005930", 9899, t)
        assert sig2 is not None and sig2.reason == "tick_stop_loss"

    def test_range_bottom_entry_boundary_tp_1_8pct_sl_neg0_9pct(self):
        """A안: range_bottom_entry TP=+1.8%, SL=-0.9% 경계."""
        now = datetime.now(KST)
        self.rules.register_entry("005930", "range_bottom_entry", 10000, now)
        t = now + timedelta(seconds=30)

        assert self.rules.check_exit("005930", 10150, t) is None  # +1.5% 미도달
        sig = self.rules.check_exit("005930", 10181, t)  # +1.81%
        assert sig is not None and sig.reason == "tick_take_profit"

        assert self.rules.check_exit("005930", 9920, t) is None  # -0.8% 미도달
        sig2 = self.rules.check_exit("005930", 9899, t)  # -1.01%
        assert sig2 is not None and sig2.reason == "tick_stop_loss"
