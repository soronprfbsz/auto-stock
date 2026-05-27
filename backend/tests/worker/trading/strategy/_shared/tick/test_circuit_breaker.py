from datetime import datetime, timedelta, timezone

from app.worker.trading.strategy._shared.tick.circuit_breaker import TickCircuitBreaker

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

    def test_seed_daily_entries_enforces_cap_after_restart(self):
        # 엔진 재시작 시 인메모리 카운터가 0으로 리셋되어 캡이 무력화되던 버그 회귀 방지.
        # DB 집계로 당일 진입 횟수를 시드하면 재시작 직후에도 캡이 즉시 적용돼야 한다.
        cb = self._cb(3)
        cb.seed_daily_entries({"005930": 3, "000660": 1})
        now = datetime.now(KST)
        assert cb.can_enter("005930", now) is False  # 이미 3회 → 캡 도달
        assert "max_daily_entries" in cb.block_reason
        assert cb.can_enter("000660", now) is True  # 1회 → 여유
        assert cb.daily_entries == 4  # 집계 합

    def test_seed_daily_entries_replaces_not_accumulates(self):
        # 재호출 시 누적이 아니라 대체(idempotent) — 중복 시드로 과대계상되지 않아야 한다.
        cb = self._cb(3)
        cb.seed_daily_entries({"005930": 2})
        cb.seed_daily_entries({"005930": 1})
        now = datetime.now(KST)
        cb.record_entry("005930", now)  # 1 → 2
        cb.record_entry("005930", now)  # 2 → 3
        assert cb.can_enter("005930", now) is False
        assert cb.daily_entries == 3

    def test_seed_daily_entries_ignored_when_cap_zero(self):
        # cap=0(무제한)이면 시드해도 진입 가능.
        cb = self._cb(0)
        cb.seed_daily_entries({"005930": 99})
        assert cb.can_enter("005930", datetime.now(KST)) is True


class TestClassifyExitReason:
    """청산사유 분류 — engine._on_exit_result의 record_loss/profit 매칭에 사용.

    2026-05-26 아주IB투자(027360) 사례에서 tick_time_exit이 분류 밖이라 streak가 갱신
    안 됐던 버그 회귀 방지. stop_loss/time_exit/no_momentum=loss,
    take_profit/be_plus/trailing=profit.
    """

    def test_loss_reasons(self):
        from app.worker.trading.strategy._shared.tick.circuit_breaker import classify_exit_reason

        assert classify_exit_reason("tick_stop_loss") == "loss"
        assert classify_exit_reason("tick_time_exit") == "loss"
        assert classify_exit_reason("tick_no_momentum") == "loss"

    def test_profit_reasons(self):
        from app.worker.trading.strategy._shared.tick.circuit_breaker import classify_exit_reason

        assert classify_exit_reason("tick_take_profit") == "profit"
        assert classify_exit_reason("tick_be_plus_exit") == "profit"
        assert classify_exit_reason("tick_trailing_stop") == "profit"

    def test_unknown_or_empty(self):
        from app.worker.trading.strategy._shared.tick.circuit_breaker import classify_exit_reason

        assert classify_exit_reason("") == "unknown"
        assert classify_exit_reason("market_close") == "unknown"
        assert classify_exit_reason(None) == "unknown"  # type: ignore[arg-type]


class TestSeedLossStreaks:
    """엔진 재시작 시 streak·cooldown 복원."""

    def _cb(self, loss_streak_cooldown_min: int = 15) -> TickCircuitBreaker:
        return TickCircuitBreaker(
            reentry_cooldown_sec=0,
            loss_streak_cooldown_min=loss_streak_cooldown_min,
            loss_streak_hard_limit=4,
        )

    def test_streak_2_with_recent_loss_blocks_for_cooldown(self):
        # 2회 손실 + 최근(now-1분) → 15분 cooldown 활성 → can_enter False
        cb = self._cb(15)
        now = datetime.now(KST)
        cb.seed_loss_streaks({"005930": (2, now - timedelta(minutes=1))}, now=now)
        assert cb.can_enter("005930", now) is False
        assert cb.block_reason.startswith("stock_loss_streak")

    def test_streak_2_with_old_loss_no_active_cooldown(self):
        # 2회 손실 + 오래 전(now-30분) → cooldown 이미 만료 → can_enter True
        cb = self._cb(15)
        now = datetime.now(KST)
        cb.seed_loss_streaks({"005930": (2, now - timedelta(minutes=30))}, now=now)
        assert cb.can_enter("005930", now) is True

    def test_streak_zero_ignored(self):
        cb = self._cb(15)
        now = datetime.now(KST)
        cb.seed_loss_streaks({"005930": (0, now)}, now=now)
        assert cb.can_enter("005930", now) is True

    def test_streak_hard_limit_blocks_until_eod(self):
        # 4회+ → hard limit, 당일 종료까지 차단
        cb = self._cb(15)
        now = datetime.now(KST).replace(hour=10, minute=0, second=0, microsecond=0)
        cb.seed_loss_streaks({"005930": (4, now - timedelta(minutes=5))}, now=now)
        assert cb.can_enter("005930", now) is False


class TestSeedLastEntryTs:
    """엔진 재시작 시 마지막 진입 시각 복원 → 재진입 쿨다운 영속화."""

    def test_recent_entry_blocks_reentry(self):
        cb = TickCircuitBreaker(reentry_cooldown_sec=60)
        now = datetime.now(KST)
        cb.seed_last_entry_ts({"005930": now - timedelta(seconds=20)})
        assert cb.can_enter("005930", now) is False
        assert cb.block_reason.startswith("reentry_cooldown")

    def test_old_entry_does_not_block(self):
        cb = TickCircuitBreaker(reentry_cooldown_sec=60)
        now = datetime.now(KST)
        cb.seed_last_entry_ts({"005930": now - timedelta(seconds=120)})
        assert cb.can_enter("005930", now) is True


class TestMaxDailyLossesPerStock:
    """일일 손실 cap — profit으로 리셋 안 되는 누적 카운터.

    047040 대우건설 2026-05-26 패턴(익절→손실→재진입→손실) 회귀 방지.
    streak는 profit으로 리셋되지만 이 카운터는 안 됨 → "오늘 N번 손실 = 종료" 강제.
    """

    def test_blocks_after_threshold(self):
        cb = TickCircuitBreaker(reentry_cooldown_sec=0, max_daily_losses_per_stock=2)
        cb.record_loss("005930")
        assert cb.can_enter("005930") is True  # 1회
        cb.record_loss("005930")
        assert cb.can_enter("005930") is False  # 2회 도달
        assert "max_daily_losses_per_stock" in cb.block_reason

    def test_profit_does_not_reset_daily_losses(self):
        cb = TickCircuitBreaker(reentry_cooldown_sec=0, max_daily_losses_per_stock=2)
        cb.record_loss("005930")  # daily=1, streak=1
        cb.record_profit("005930")  # streak=0, daily 유지=1
        cb.record_loss("005930")  # daily=2 → 차단
        assert cb.can_enter("005930") is False

    def test_zero_means_disabled(self):
        # max_daily_losses_per_stock=0이면 손실이 누적돼도 이 게이트로 인한 차단 없음.
        # (loss_streak cooldown은 별개라 격리 테스트 위해 seed로 직접 카운트 주입.)
        cb = TickCircuitBreaker(reentry_cooldown_sec=0, max_daily_losses_per_stock=0)
        cb.seed_daily_losses({"005930": 99})
        assert cb.can_enter("005930") is True

    def test_per_stock(self):
        cb = TickCircuitBreaker(reentry_cooldown_sec=0, max_daily_losses_per_stock=2)
        cb.record_loss("005930")
        cb.record_loss("005930")
        assert cb.can_enter("005930") is False
        assert cb.can_enter("000660") is True

    def test_reset_daily_clears_daily_losses(self):
        cb = TickCircuitBreaker(reentry_cooldown_sec=0, max_daily_losses_per_stock=2)
        cb.record_loss("005930")
        cb.record_loss("005930")
        cb.reset_daily()
        assert cb.can_enter("005930") is True

    def test_seed_daily_losses(self):
        cb = TickCircuitBreaker(reentry_cooldown_sec=0, max_daily_losses_per_stock=2)
        cb.seed_daily_losses({"005930": 2, "000660": 1})
        assert cb.can_enter("005930") is False
        assert cb.can_enter("000660") is True


class TestPostSellCooldown:
    """매도 후 같은 종목 재진입 cooldown — sell 시각 기준.

    `_last_entry_ts` 기반 reentry_cooldown(buy 시각)과 직교 — 1초 만에 sell→buy 같은
    충동 재진입을 막는다(047040 2026-05-26 사례).
    """

    def test_blocks_within_window(self):
        cb = TickCircuitBreaker(reentry_cooldown_sec=0, post_sell_cooldown_sec=300)
        now = datetime.now(KST)
        cb.record_sell("005930", now)
        assert cb.can_enter("005930", now + timedelta(seconds=1)) is False
        assert "post_sell_cooldown" in cb.block_reason
        assert cb.can_enter("005930", now + timedelta(seconds=299)) is False

    def test_allows_after_window(self):
        cb = TickCircuitBreaker(reentry_cooldown_sec=0, post_sell_cooldown_sec=300)
        now = datetime.now(KST)
        cb.record_sell("005930", now)
        assert cb.can_enter("005930", now + timedelta(seconds=301)) is True

    def test_zero_means_disabled(self):
        cb = TickCircuitBreaker(reentry_cooldown_sec=0, post_sell_cooldown_sec=0)
        now = datetime.now(KST)
        cb.record_sell("005930", now)
        assert cb.can_enter("005930", now + timedelta(seconds=1)) is True

    def test_per_stock(self):
        cb = TickCircuitBreaker(reentry_cooldown_sec=0, post_sell_cooldown_sec=300)
        now = datetime.now(KST)
        cb.record_sell("005930", now)
        assert cb.can_enter("000660", now + timedelta(seconds=1)) is True

    def test_seed_last_sell_ts(self):
        cb = TickCircuitBreaker(reentry_cooldown_sec=0, post_sell_cooldown_sec=300)
        now = datetime.now(KST)
        cb.seed_last_sell_ts({"005930": now - timedelta(seconds=60)})
        assert cb.can_enter("005930", now) is False
