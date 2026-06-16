from datetime import datetime, timedelta, timezone

from app.worker.trading.strategy._shared.tick.tick_exit_rules import TickExitRules

KST = timezone(timedelta(hours=9))


class TestTrailingStop:
    """진입가 대비 peak 수익률에서 일정 % 되돌렸을 때 청산하는 트레일링 스톱.

    BE+(고정 임계 익절) 위 단계에서 추세 추격 후 반전 지점에 확정한다.
    activation_pct=0 이면 비활성화 (기본 동작).
    """

    def _rules(self, activation: float = 0.012, drop: float = 0.005) -> TickExitRules:
        return TickExitRules(
            trailing_stop_activation_pct=activation,
            trailing_stop_drop_pct=drop,
            min_hold_floor_sec=0.0,
        )

    def test_disabled_by_default(self):
        rules = TickExitRules()
        now = datetime.now(KST)
        rules.register_entry("005930", "tick_impulse", 10000, now)
        # peak +1.5% 후 +0.5% 로 1% 되돌림 — 비활성이라 trailing 미발동
        rules.check_exit("005930", 10150, now + timedelta(seconds=60))
        signal = rules.check_exit("005930", 10050, now + timedelta(seconds=90))
        assert signal is None or signal.reason != "tick_trailing_stop"

    def test_trailing_does_not_fire_below_activation(self):
        rules = self._rules(activation=0.012, drop=0.005)
        now = datetime.now(KST)
        rules.register_entry("005930", "tick_impulse", 10000, now)
        # peak +1.0% (< 1.2% activation) → 0.4% 로 0.6% 되돌렸지만 발동 X
        rules.check_exit("005930", 10100, now + timedelta(seconds=60))
        signal = rules.check_exit("005930", 10040, now + timedelta(seconds=90))
        assert signal is None or signal.reason != "tick_trailing_stop"

    def test_trailing_fires_after_drop_from_peak(self):
        rules = self._rules(activation=0.012, drop=0.005)
        now = datetime.now(KST)
        rules.register_entry("005930", "tick_impulse", 10000, now)
        # peak +1.5%
        rules.check_exit("005930", 10150, now + timedelta(seconds=60))
        # peak +1.5% → +0.9% 로 0.6% 되돌림 (>= drop 0.5%) → 발동
        signal = rules.check_exit("005930", 10090, now + timedelta(seconds=90))
        assert signal is not None
        assert signal.reason == "tick_trailing_stop"

    def test_trailing_no_fire_within_drop(self):
        rules = self._rules(activation=0.012, drop=0.005)
        now = datetime.now(KST)
        rules.register_entry("005930", "tick_impulse", 10000, now)
        # peak +1.5%
        rules.check_exit("005930", 10150, now + timedelta(seconds=60))
        # peak +1.5% → +1.2% 로 0.3% 되돌림 (< drop 0.5%) → 미발동
        signal = rules.check_exit("005930", 10120, now + timedelta(seconds=90))
        assert signal is None or signal.reason != "tick_trailing_stop"

    def test_stop_loss_takes_priority_over_trailing(self):
        rules = self._rules(activation=0.012, drop=0.005)
        now = datetime.now(KST)
        rules.register_entry("005930", "tick_impulse", 10000, now)
        # peak +1.5% 후 SL(-1.0%) 도달 — SL 우선
        rules.check_exit("005930", 10150, now + timedelta(seconds=60))
        signal = rules.check_exit("005930", 9890, now + timedelta(seconds=90))
        assert signal is not None
        assert signal.reason == "tick_stop_loss"

    def test_take_profit_takes_priority_over_trailing(self):
        rules = self._rules(activation=0.012, drop=0.005)
        now = datetime.now(KST)
        rules.register_entry("005930", "tick_impulse", 10000, now)
        # peak 누적 후 다시 TP 임계 초과 — TP 우선
        rules.check_exit("005930", 10150, now + timedelta(seconds=60))
        # tick_impulse tp=+2.0% → 10210 발동
        signal = rules.check_exit("005930", 10210, now + timedelta(seconds=90))
        assert signal is not None
        assert signal.reason == "tick_take_profit"

    def test_configure_can_enable_trailing(self):
        rules = TickExitRules(min_hold_floor_sec=0.0)
        rules.configure(trailing_stop_activation_pct=0.012, trailing_stop_drop_pct=0.005)
        now = datetime.now(KST)
        rules.register_entry("005930", "tick_impulse", 10000, now)
        rules.check_exit("005930", 10150, now + timedelta(seconds=60))
        signal = rules.check_exit("005930", 10090, now + timedelta(seconds=90))
        assert signal is not None
        assert signal.reason == "tick_trailing_stop"

    def test_min_hold_floor_blocks_trailing(self):
        # min_hold_floor 60s — peak 가 이미 활성화돼도 floor 이전엔 trailing 차단
        rules = TickExitRules(
            trailing_stop_activation_pct=0.012,
            trailing_stop_drop_pct=0.005,
            min_hold_floor_sec=60.0,
        )
        now = datetime.now(KST)
        rules.register_entry("005930", "tick_impulse", 10000, now)
        rules.check_exit("005930", 10150, now + timedelta(seconds=20))
        signal = rules.check_exit("005930", 10090, now + timedelta(seconds=40))
        assert signal is None or signal.reason != "tick_trailing_stop"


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

    def test_tick_impulse_boundary_tp_1_2pct_sl_neg0_6pct(self):
        """2026-05-15: tick_impulse TP=+1.2%, SL=-0.6% (다른 보수 신호와 정렬). 14일 trade 분석
        에서 TP 2.0% 도달률 13%, SL 39%로 비효율 + net 비용 0.3% 반영 시 R:R 비대칭 → 1.2%/-0.6%.
        """
        now = datetime.now(KST)
        self.rules.register_entry("005930", "tick_impulse", 10000, now)
        t = now + timedelta(seconds=30)

        # +1.0% = 10100 → 미도달
        assert self.rules.check_exit("005930", 10100, t) is None
        # +1.21% = 10121 → TP 발동
        sig = self.rules.check_exit("005930", 10121, t)
        assert sig is not None and sig.reason == "tick_take_profit"

        # -0.5% = 9950 → 미발동
        assert self.rules.check_exit("005930", 9950, t) is None
        # -0.61% = 9939 → SL 발동
        sig2 = self.rules.check_exit("005930", 9939, t)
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
        # 160초 + pnl=-0.55% → no_momentum (>=150s + <=-0.5%, SL=-0.6% 미도달)
        sig = self.rules.check_exit("005930", 9945, now + timedelta(seconds=160))
        assert sig is not None
        assert sig.reason == "tick_no_momentum"


class TestMinHoldFloor:
    """min_hold_floor_sec — 진입 직후 시간 기반 청산(no_momentum/timeout) 차단.

    elapsed 계산 오류(고아 holding 재등록 race) 또는 호가 노이즈로 인한
    즉시 손절 방지. SL/TP 는 가격 사실이므로 floor 무관하게 즉발.
    """

    def test_no_momentum_blocked_within_floor(self):
        """30초 미만 + 손실 -0.3% 라도 no_momentum 발동 안 함."""
        rules = TickExitRules(min_hold_floor_sec=30.0)
        now = datetime.now(KST)
        # entry_time 을 과거로 잡아 elapsed 가 200s+ 이지만 register_entry 시점은 now
        rules.register_entry("005930", "tick_impulse", 10000, now)
        # elapsed=10s, pnl=-0.3% — 일반적으로 no_momentum (-0.2% 임계)에 걸리지 않지만
        # min_hold_floor 가 시간 기반 청산을 차단하는지 확인
        sig = rules.check_exit("005930", 9970, now + timedelta(seconds=10))
        assert sig is None

    def test_no_momentum_blocked_even_when_elapsed_meets_threshold(self):
        """elapsed=200s 라도 floor 30s 가 적용되어야 한다? — 아니, floor 는 최소값.
        elapsed >= floor 이면 일반 로직 적용.
        """
        rules = TickExitRules(min_hold_floor_sec=30.0)
        now = datetime.now(KST)
        rules.register_entry("005930", "tick_impulse", 10000, now)
        # 200초 + pnl=-0.55% → no_momentum (SL=-0.6% 미도달, no_mom=-0.5% 도달)
        sig = rules.check_exit("005930", 9945, now + timedelta(seconds=200))
        assert sig is not None
        assert sig.reason == "tick_no_momentum"

    def test_stop_loss_fires_within_floor_period(self):
        """SL 은 floor 무관 — 가격이 SL 임계 도달 시 즉시 발동 (가격 사실 우선)."""
        rules = TickExitRules(min_hold_floor_sec=30.0)
        now = datetime.now(KST)
        rules.register_entry("005930", "tick_impulse", 10000, now)
        # 10초 후 -1.5% → tick_impulse SL=-1.0% 위반
        sig = rules.check_exit("005930", 9850, now + timedelta(seconds=10))
        assert sig is not None
        assert sig.reason == "tick_stop_loss"

    def test_take_profit_fires_within_floor_period(self):
        """TP 도 floor 무관 — 가격이 TP 임계 도달 시 즉시 발동."""
        rules = TickExitRules(min_hold_floor_sec=30.0)
        now = datetime.now(KST)
        rules.register_entry("005930", "tick_impulse", 10000, now)
        # 5초 후 +2.5% → tick_impulse TP=+2.0% 도달
        sig = rules.check_exit("005930", 10250, now + timedelta(seconds=5))
        assert sig is not None
        assert sig.reason == "tick_take_profit"

    def test_timeout_blocked_within_floor(self):
        """timeout 도 floor 적용 (시간 기반 청산이므로)."""
        rules = TickExitRules(min_hold_floor_sec=30.0)
        now = datetime.now(KST)
        # tick_impulse timeout=240s. 짧은 timeout 신호로 테스트하려면 다른 신호.
        # default_params timeout=180s 신호도 floor 내에선 차단되는지 확인.
        rules.register_entry("005930", "momentum_breakout", 10000, now)
        # elapsed=20s (floor 미만), pnl=0
        sig = rules.check_exit("005930", 10000, now + timedelta(seconds=20))
        assert sig is None  # floor 차단

    def test_floor_default_value(self):
        """기본값 30초 검증."""
        rules = TickExitRules()
        assert rules._min_hold_floor_sec == 30.0

    def test_configure_min_hold_floor(self):
        """configure 로 런타임 변경 가능."""
        rules = TickExitRules(min_hold_floor_sec=30.0)
        rules.configure(min_hold_floor_sec=60.0)
        assert rules._min_hold_floor_sec == 60.0


class TestUpdateEntryPrice:
    """unconfirmed→filled 승격으로 holding.average_buy_price 갱신 시
    tick_exit_rules entry 의 buy_price 도 동기화되어야 SL/TP 정확.
    """

    def test_update_entry_price_no_entry(self):
        rules = TickExitRules()
        # 등록 안 된 종목
        assert rules.update_entry_price("005930", 10000) is False

    def test_update_entry_price_changes_value(self):
        rules = TickExitRules()
        now = datetime.now(KST)
        rules.register_entry("005930", "tick_impulse", 10000, now)
        # 0.5% 차이 — 갱신 적용
        assert rules.update_entry_price("005930", 10050) is True
        # SL 계산이 새 buy_price 기준으로 동작하는지 확인
        # tick_impulse SL=-1.0% → 10050 * 0.99 = 9949.5
        sig = rules.check_exit("005930", 9940, now + timedelta(seconds=10))
        assert sig is not None
        assert sig.reason == "tick_stop_loss"

    def test_update_entry_price_ignores_tiny_change(self):
        """0.1% 미만 차이는 무시 (round-trip 노이즈 방지)."""
        rules = TickExitRules()
        now = datetime.now(KST)
        rules.register_entry("005930", "tick_impulse", 10000, now)
        # 0.05% 차이 — 갱신 안 함
        assert rules.update_entry_price("005930", 10005) is False

    def test_update_entry_price_rejects_invalid_price(self):
        rules = TickExitRules()
        now = datetime.now(KST)
        rules.register_entry("005930", "tick_impulse", 10000, now)
        assert rules.update_entry_price("005930", 0) is False
        assert rules.update_entry_price("005930", -100) is False


class TestSignalSpecificNoMomentum:
    """신호별 no_momentum 차등화 — 추세 신호(빠른 손절) vs 역추세 신호(시간 여유).

    5/8 09:25~09:38 사고 분석 기반:
    - range_bottom_entry (역추세 반등 매수): 기본 -0.2%/150s 임계가 노이즈 손절기
      → 240s/-0.4%로 완화. 1차 흔들림 인내 후 평균회귀 기회 보존.
    - tick_impulse / strength_surge (추세 추종): 기존 150s/-0.2% 유지 — 모멘텀 깨지면 즉시 컷.
    """

    def test_range_bottom_entry_holds_longer(self):
        """range_bottom_entry: 200초 + pnl=-0.3% 라도 240s 미만이라 no_momentum 안 발동."""
        rules = TickExitRules()
        now = datetime.now(KST)
        rules.register_entry("005930", "range_bottom_entry", 10000, now)
        # 200s + -0.3%: 기본 임계(-0.2%/150s)는 통과하지만 신호별 임계(240s)는 미달
        sig = rules.check_exit("005930", 9970, now + timedelta(seconds=200))
        assert sig is None

    def test_range_bottom_entry_triggers_at_signal_specific_threshold(self):
        """range_bottom_entry: 250초 + pnl=-0.5% 면 신호별 임계(240s/-0.4%) 도달 → 발동."""
        rules = TickExitRules()
        now = datetime.now(KST)
        rules.register_entry("005930", "range_bottom_entry", 10000, now)
        sig = rules.check_exit("005930", 9950, now + timedelta(seconds=250))
        assert sig is not None
        assert sig.reason == "tick_no_momentum"

    def test_range_bottom_entry_pnl_within_threshold_no_trigger(self):
        """range_bottom_entry: 260s + pnl=-0.3% 는 신호별 임계(-0.4%) 보다 약해 발동 안 함.
        timeout(270s) 이전 시점에 no_momentum 임계만 검증.
        """
        rules = TickExitRules()
        now = datetime.now(KST)
        rules.register_entry("005930", "range_bottom_entry", 10000, now)
        sig = rules.check_exit("005930", 9970, now + timedelta(seconds=260))
        assert sig is None

    def test_tick_impulse_keeps_default_aggressive_threshold(self):
        """tick_impulse: 추세 신호 — 150s/-0.5% 임계 (2026-05-15 -0.2→-0.5% 완화).
        SL=-0.6% 와 nomom=-0.5% 사이 좁은 구간(-0.55%)에서만 nomom 단독 발동.
        """
        rules = TickExitRules()
        now = datetime.now(KST)
        rules.register_entry("005930", "tick_impulse", 10000, now)
        # 160s + pnl=-0.3% → 미발동 (이전 -0.2% 임계 vs 현재 -0.5%)
        sig_too_small = rules.check_exit("005930", 9970, now + timedelta(seconds=160))
        assert sig_too_small is None
        # 160s + pnl=-0.55% → nomom 발동 (SL=-0.6% 미도달)
        sig = rules.check_exit("005930", 9945, now + timedelta(seconds=160))
        assert sig is not None
        assert sig.reason == "tick_no_momentum"

    def test_volume_spike_uses_relaxed_threshold(self):
        """volume_spike: 240s/-0.4% 까지 인내 — 200s + -0.3% 면 발동 안 함."""
        rules = TickExitRules()
        now = datetime.now(KST)
        rules.register_entry("005930", "volume_spike", 10000, now)
        sig = rules.check_exit("005930", 9970, now + timedelta(seconds=200))
        assert sig is None

    def test_orderbook_imbalance_intermediate(self):
        """orderbook_imbalance: 180s/-0.3% 중간값."""
        rules = TickExitRules()
        now = datetime.now(KST)
        rules.register_entry("005930", "orderbook_imbalance", 10000, now)
        # 190s + -0.4% → 신호별 임계 충족
        sig = rules.check_exit("005930", 9960, now + timedelta(seconds=190))
        assert sig is not None
        assert sig.reason == "tick_no_momentum"
        # 같은 시점 -0.2% 면 임계(-0.3%) 미달 → 발동 안 함
        rules2 = TickExitRules()
        rules2.register_entry("005930", "orderbook_imbalance", 10000, now)
        sig2 = rules2.check_exit("005930", 9980, now + timedelta(seconds=190))
        assert sig2 is None

    def test_unknown_signal_falls_back_to_default(self):
        """등록 안 된 신호(momentum_breakout 등)는 클래스 default 값 사용."""
        rules = TickExitRules(no_momentum_sec=150.0, no_momentum_min_loss_pct=-0.002)
        now = datetime.now(KST)
        rules.register_entry("005930", "momentum_breakout", 10000, now)
        # 160s + -0.3% → default 임계 충족
        sig = rules.check_exit("005930", 9970, now + timedelta(seconds=160))
        assert sig is not None
        assert sig.reason == "tick_no_momentum"


class TestConfigOverridesPerSignalNoMomentum:
    """DB config(tick_exit)의 글로벌 no_momentum_sec/min_loss_pct가 per-signal
    모듈 기본값(_SIGNAL_NO_MOMENTUM)을 덮어야 한다.

    버그(2026-05-28~29 scalping_vwap 실거래): config 가 no_momentum_sec=999999
    (비활성)을 주입해도, register_entry 가 _SIGNAL_NO_MOMENTUM 모듈 상수를 직접
    참조해 range_bottom_entry 의 240s/-0.4% 가 그대로 적용 → 5분 timeout 전에
    no_momentum 이 먼저 손실 확정(034220/242040/395160 등). configure 로 명시
    주입한 글로벌 값이 per-signal 을 덮어야 의도(5분 보유 후 timeout)대로 동작.
    """

    def test_configured_no_momentum_overrides_per_signal_default(self):
        rules = TickExitRules()
        rules.configure(no_momentum_sec=999999, no_momentum_min_loss_pct=-0.02)
        now = datetime.now(KST)
        rules.register_entry("005930", "range_bottom_entry", 10000, now)
        # per-signal 기본이면 250s/-0.5% 에서 no_momentum 발동했을 것.
        # config override(999999s) 면 비활성 → no_momentum 발동 안 함.
        sig = rules.check_exit("005930", 9950, now + timedelta(seconds=250))
        assert sig is None or sig.reason != "tick_no_momentum"

    def test_configured_no_momentum_applies_to_all_signals(self):
        """config 주입 시 vwap_reversion_entry 등 _SIGNAL_NO_MOMENTUM 에 없는
        신호도 동일하게 글로벌 값 적용 (기존 fallback 경로와 일관)."""
        rules = TickExitRules()
        rules.configure(no_momentum_sec=999999, no_momentum_min_loss_pct=-0.02)
        now = datetime.now(KST)
        rules.register_entry("005930", "vwap_reversion_entry", 10000, now)
        sig = rules.check_exit("005930", 9950, now + timedelta(seconds=300))
        assert sig is None or sig.reason != "tick_no_momentum"

    def test_per_signal_default_preserved_without_config(self):
        """config override 가 없으면 기존 per-signal 차등은 그대로 유지(회귀 가드)."""
        rules = TickExitRules()
        now = datetime.now(KST)
        rules.register_entry("005930", "range_bottom_entry", 10000, now)
        # range_bottom_entry per-signal: 240s/-0.4% → 250s/-0.5% 에서 발동
        sig = rules.check_exit("005930", 9950, now + timedelta(seconds=250))
        assert sig is not None
        assert sig.reason == "tick_no_momentum"


class TestOrphanReregisterUsesConfigProfile:
    """엔진 재시작으로 orphan 된 holding 을 momentum_breakout 으로 재등록할 때,
    config 가 주입한 청산 프로파일(가장 보수적: 넓은 SL·긴 timeout)을 따라야 한다.

    버그(2026-05-29 scalping_vwap 실거래): 09:31 배포가 ~09:44 컨테이너 재생성 →
    in-memory _entries 소실 → _ensure_exit_registered 가 보유 종목을
    "momentum_breakout" 으로 재등록 → register_entry 가 config 에 없는 이 신호에
    _DEFAULT_PARAMS(SL -0.6%/timeout 180s)를 적용. 결과로 034220 이 config 의도
    -2% 가 아닌 -0.6% 에서 손절(최저가 15510, -2%=15317 미도달), 395160 이 300s
    가 아닌 180s 에서 timeout. config 의 가장 보수적 값으로 fallback 해야 한다.
    """

    def _configured_rules(self) -> TickExitRules:
        rules = TickExitRules()
        # scalping_vwap 재현: 전 신호 SL -2%, timeout 300s
        rules.configure(
            signal_params={
                "range_bottom_entry": {"tp_pct": 9.99, "sl_pct": -0.02, "timeout_sec": 300},
                "vwap_reversion_entry": {"tp_pct": 9.99, "sl_pct": -0.02, "timeout_sec": 300},
            }
        )
        return rules

    def test_orphan_sl_uses_config_widest(self):
        rules = self._configured_rules()
        now = datetime.now(KST)
        rules.register_entry("034220", "momentum_breakout", 15630, now)
        # -0.77%(15510): config -2% 미달 → SL 발동 안 함 (수정 전엔 _DEFAULT -0.6%로 발동)
        sig = rules.check_exit("034220", 15510, now + timedelta(seconds=60))
        assert sig is None or sig.reason != "tick_stop_loss"
        # -2.1%(15301): config -2% 도달 → SL 발동
        sig2 = rules.check_exit("034220", 15301, now + timedelta(seconds=60))
        assert sig2 is not None and sig2.reason == "tick_stop_loss"

    def test_orphan_timeout_uses_config_longest(self):
        rules = self._configured_rules()
        now = datetime.now(KST)
        rules.register_entry("395160", "momentum_breakout", 52015, now)
        # 200s, pnl~0: _DEFAULT 180s면 timeout 발동했을 것. config 300s면 미발동.
        sig = rules.check_exit("395160", 52015, now + timedelta(seconds=200))
        assert sig is None or sig.reason != "tick_time_exit"
        # 305s: config 300s 도달 → timeout
        sig2 = rules.check_exit("395160", 52015, now + timedelta(seconds=305))
        assert sig2 is not None and sig2.reason == "tick_time_exit"

    def test_orphan_default_preserved_without_config(self):
        """config 미주입이면 기존 _DEFAULT_PARAMS(-0.6%/180s) 유지(회귀 가드)."""
        rules = TickExitRules()
        now = datetime.now(KST)
        rules.register_entry("005930", "momentum_breakout", 10000, now)
        # -0.7% → _DEFAULT -0.6% 도달 → SL
        sig = rules.check_exit("005930", 9930, now + timedelta(seconds=30))
        assert sig is not None and sig.reason == "tick_stop_loss"


class TestTrailingStopMinFloor:
    """trailing stop 손익분기 하한 가드 — 되밀린 현재가가 floor 미만이면 trailing 미발동.

    노이즈 down-tick 오버슈트로 수수료 손해를 확정하는 것을 방지(2026-06-16 004310:
    peak +1.71% → 1틱 급락 7620(+0.13%)에서 trailing 발동, 다음 틱 7670 반등).
    floor 미만이면 trailing 대신 재난 SL/timeout 에 위임한다. floor=0(기본)이면 비활성.
    """

    def _rules(self, floor: float) -> TickExitRules:
        return TickExitRules(
            trailing_stop_activation_pct=0.015,
            trailing_stop_drop_pct=0.01,
            trailing_stop_min_floor_pct=floor,
            min_hold_floor_sec=0.0,
        )

    def test_trailing_blocked_below_min_floor(self):
        rules = self._rules(floor=0.004)
        now = datetime.now(KST)
        rules.register_entry("004310", "range_bottom_entry", 7610, now)
        rules.check_exit("004310", 7740, now + timedelta(seconds=60))  # peak +1.71%
        # 1틱 급락 7620 = +0.13% < floor 0.4% → trailing 미발동 (SL/timeout 으로 위임)
        signal = rules.check_exit("004310", 7620, now + timedelta(seconds=64))
        assert signal is None or signal.reason != "tick_trailing_stop"

    def test_trailing_fires_at_or_above_min_floor(self):
        rules = self._rules(floor=0.004)
        now = datetime.now(KST)
        rules.register_entry("004310", "range_bottom_entry", 7610, now)
        rules.check_exit("004310", 7740, now + timedelta(seconds=60))  # peak +1.71%
        # 7650 = +0.53% >= floor 0.4% 이고 peak 에서 1.18% 되돌림 → 발동
        signal = rules.check_exit("004310", 7650, now + timedelta(seconds=66))
        assert signal is not None
        assert signal.reason == "tick_trailing_stop"

    def test_min_floor_zero_does_not_block(self):
        # floor 0.0(기본) = 비활성 → 기존 동작(floor 미만 가드 없음) 유지(회귀 가드)
        rules = self._rules(floor=0.0)
        now = datetime.now(KST)
        rules.register_entry("004310", "range_bottom_entry", 7610, now)
        rules.check_exit("004310", 7740, now + timedelta(seconds=60))
        signal = rules.check_exit("004310", 7620, now + timedelta(seconds=64))
        assert signal is not None
        assert signal.reason == "tick_trailing_stop"

    def test_configure_sets_min_floor(self):
        rules = TickExitRules(
            trailing_stop_activation_pct=0.015,
            trailing_stop_drop_pct=0.01,
            min_hold_floor_sec=0.0,
        )
        rules.configure(trailing_stop_min_floor_pct=0.004)
        now = datetime.now(KST)
        rules.register_entry("004310", "range_bottom_entry", 7610, now)
        rules.check_exit("004310", 7740, now + timedelta(seconds=60))
        signal = rules.check_exit("004310", 7620, now + timedelta(seconds=64))
        assert signal is None or signal.reason != "tick_trailing_stop"
