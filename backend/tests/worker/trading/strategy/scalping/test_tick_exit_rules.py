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
        # tick_impulse timeout=240s, +0.1% (BE+ 0.8% 미달, no_momentum 손실 영역 아님)
        signal = self.rules.check_exit("005930", 10010, now + timedelta(seconds=250))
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

    def test_default_params_momentum_breakout_boundary_tp_1_2pct_sl_neg0_6pct(self):
        """_DEFAULT_PARAMS: signal_params 미등록 신호 fallback → TP +1.2%, SL -0.6% 경계.

        2026-05-04 default TP +1.0%/SL -0.5% → +1.2%/-0.6% 상향. 운영 데이터에서
        default 적용 trade가 +0.82~+0.95% 에 조기 cut 되고 직후 +1.65~+2.48% 까지
        상승한 케이스 다수 → 보수신호와 동일하게 정렬.
        """
        now = datetime.now(KST)
        self.rules.register_entry("005930", "momentum_breakout", 10000, now)
        t = now + timedelta(seconds=30)

        # +1.0% (이전 기본 TP) → 새 설정에서 미발동
        assert self.rules.check_exit("005930", 10100, t) is None
        # +1.21% → 새 설정에서 TP 발동
        sig = self.rules.check_exit("005930", 10121, t)
        assert sig is not None and sig.reason == "tick_take_profit"

        # -0.5% (이전 기본 SL) → 새 설정에서 미발동
        assert self.rules.check_exit("005930", 9950, t) is None
        # -0.61% → 새 설정에서 SL 발동
        sig2 = self.rules.check_exit("005930", 9939, t)
        assert sig2 is not None and sig2.reason == "tick_stop_loss"


class TestTimeBasedBePlusExit:
    """마하세븐 '먹으면 튀어라' — be_plus_sec 경과 + pnl >= be_plus_pct 시 익절."""

    def setup_method(self):
        # 기본 be_plus_sec=90s, be_plus_pct=+0.8%
        self.rules = TickExitRules()

    def test_no_be_plus_before_threshold_seconds(self):
        """90초 미달이면 양수 영역이라도 BE+ 발동 안 함 (수익 더 키울 여지 보존)."""
        now = datetime.now(KST)
        self.rules.register_entry("005930", "tick_impulse", 10000, now)
        # +1.0% 양수, 그러나 60초밖에 안 지남 → BE+ 미발동
        assert self.rules.check_exit("005930", 10100, now + timedelta(seconds=60)) is None

    def test_no_be_plus_below_pnl_threshold(self):
        """90초 경과해도 pnl < +0.8%이면 BE+ 미발동 (timeout/no_momentum 분기로 흐름)."""
        now = datetime.now(KST)
        self.rules.register_entry("005930", "tick_impulse", 10000, now)
        # +0.7% 양수지만 0.8% 미달 → BE+ 미발동, timeout(240s) 도 미달 → None
        assert self.rules.check_exit("005930", 10070, now + timedelta(seconds=120)) is None

    def test_be_plus_triggers_at_threshold(self):
        """90초 경과 + pnl=+0.8%면 BE+ 익절 발동."""
        now = datetime.now(KST)
        self.rules.register_entry("005930", "tick_impulse", 10000, now)
        sig = self.rules.check_exit("005930", 10080, now + timedelta(seconds=90))
        assert sig is not None
        assert sig.reason == "tick_be_plus_exit"

    def test_be_plus_triggers_after_threshold_with_higher_pnl(self):
        """120초 + pnl=+1.0%이면 BE+ 발동 (tp +2.0% 미도달)."""
        now = datetime.now(KST)
        self.rules.register_entry("005930", "tick_impulse", 10000, now)
        sig = self.rules.check_exit("005930", 10100, now + timedelta(seconds=120))
        assert sig is not None
        assert sig.reason == "tick_be_plus_exit"

    def test_take_profit_takes_priority_over_be_plus(self):
        """tp 도달 시 BE+ 보다 우선 — tp 라벨 유지로 분석/리포트 일관성."""
        now = datetime.now(KST)
        self.rules.register_entry("005930", "tick_impulse", 10000, now)
        # +2.5% (tp +2.0% 초과) + 120초 → tick_take_profit 우선
        sig = self.rules.check_exit("005930", 10250, now + timedelta(seconds=120))
        assert sig is not None
        assert sig.reason == "tick_take_profit"

    def test_stop_loss_takes_priority_over_be_plus(self):
        """sl 도달 시 BE+ 보다 우선 (양수 영역 아니므로 자동이지만 명시 가드)."""
        now = datetime.now(KST)
        self.rules.register_entry("005930", "tick_impulse", 10000, now)
        sig = self.rules.check_exit("005930", 9890, now + timedelta(seconds=120))
        assert sig is not None
        assert sig.reason == "tick_stop_loss"

    def test_be_plus_takes_priority_over_timeout(self):
        """timeout 도달해도 양수+임계 충족이면 BE+ 라벨로 기록 (분석 시 timeout 노이즈 제거)."""
        now = datetime.now(KST)
        self.rules.register_entry("005930", "tick_impulse", 10000, now)
        # +0.9%, 250초 (timeout=240s) → BE+ 우선
        sig = self.rules.check_exit("005930", 10090, now + timedelta(seconds=250))
        assert sig is not None
        assert sig.reason == "tick_be_plus_exit"

    def test_timeout_still_fires_when_pnl_too_low(self):
        """pnl < 0.8%면 BE+ 안 잡고 기존 timeout 이 발동."""
        now = datetime.now(KST)
        self.rules.register_entry("005930", "tick_impulse", 10000, now)
        # +0.5%, 250초 (timeout=240s) → timeout 발동 (BE+ 0.8% 미달)
        sig = self.rules.check_exit("005930", 10050, now + timedelta(seconds=250))
        assert sig is not None
        assert sig.reason == "tick_time_exit"

    def test_configure_overrides_be_plus_params(self):
        """configure 로 be_plus_sec/be_plus_pct 런타임 변경 가능."""
        self.rules.configure(be_plus_sec=60.0, be_plus_pct=0.003)
        now = datetime.now(KST)
        self.rules.register_entry("005930", "tick_impulse", 10000, now)
        # 새 임계값(60s, +0.3%) 으로 발동 — 기본값으로는 둘 다 미달
        sig = self.rules.check_exit("005930", 10035, now + timedelta(seconds=70))
        assert sig is not None
        assert sig.reason == "tick_be_plus_exit"

    def test_no_momentum_after_be_plus_window(self):
        """BE+ 가 손실 영역에서는 발동 안 하고 no_momentum 이 먼저 잡는다 (기존 동작 유지)."""
        now = datetime.now(KST)
        self.rules.register_entry("005930", "tick_impulse", 10000, now)
        # 160초 + pnl=-0.3% → no_momentum (>=150s + <=-0.2%)
        sig = self.rules.check_exit("005930", 9970, now + timedelta(seconds=160))
        assert sig is not None
        assert sig.reason == "tick_no_momentum"
