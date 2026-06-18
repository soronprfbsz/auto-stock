"""bounce-confirmation 진입 — 신호 즉시 진입 대신 저점+bounce% 회복 확인 후 진입.

scalping_vwap이 떨어지는 칼날(VWAP 아래 매수 직후 추가 하락)을 잡는 문제 대응.
신호 확정 시 즉시 emit 하지 않고 running_min 대비 +bounce_confirm_pct 회복을 확인한
tick 에서 진입(window 내 미회복이면 skip). bounce_confirm_pct=0 이면 현행 즉시 진입.
"""

from datetime import datetime, timedelta

from app.common.market.timezone import KST
from app.worker.trading.strategy._shared.candle import Candle
from app.worker.trading.strategy._shared.tick.tick_evaluator import TickEventEvaluator


def _feed_tick(ev: TickEventEvaluator, code: str, price: int, vol: int = 200_000) -> None:
    ev.on_tick(
        code,
        {
            "type": "tick",
            "current_price": price,
            "accumulated_volume": vol,
            "accumulated_trade_value": vol * price,
            "volume": vol,
            "execution_strength": 150.0,
            "trade_sign": "1",
        },
    )


def _bullish_candles(n: int = 15) -> list[Candle]:
    out = []
    for i in range(n):
        p = 100.0 + i
        out.append(Candle(timestamp=datetime.now(KST), open=p, high=p + 1, low=p - 1, close=p + 0.5, volume=1000))
    return list(reversed(out))


def _setup_range_bottom(ev: TickEventEvaluator, code: str, current: int = 10_000) -> None:
    ev.update_prev_close(code, 9_900)
    ev.update_day_avg_volume(code, 1_000_000)
    ev._day_high[code] = 10_300
    ev._day_open[code] = 9_950.0
    ev.update_minute_candles(code, _bullish_candles(15))
    for _ in range(10):
        _feed_tick(ev, code, current)
    _feed_tick(ev, code, current + 40)  # range_high
    _feed_tick(ev, code, current)  # current = 바닥
    ev._intraday_cum_value.clear()
    ev._intraday_cum_volume.clear()


def _set_day_vwap(ev: TickEventEvaluator, code: str, vwap: int) -> None:
    ev._intraday_cum_volume[code] = 1000
    ev._intraday_cum_value[code] = float(vwap * 1000)


def _qualifying_ev(
    bounce_pct: float = 0.005,
    window_sec: int = 120,
    min_recent_60s_pct: float | None = None,
) -> TickEventEvaluator:
    return TickEventEvaluator(
        entry_mode="range_and_vwap",
        vwap_max_gap_pct=0.002,
        bounce_confirm_pct=bounce_pct,
        bounce_confirm_window_sec=window_sec,
        bounce_min_recent_60s_pct=min_recent_60s_pct,
    )


class TestBounceConfig:
    def test_default_disabled(self):
        ev = TickEventEvaluator()
        assert ev._bounce_confirm_pct == 0.0
        assert ev._bounce_confirm_window_sec == 120

    def test_constructor_injection(self):
        ev = TickEventEvaluator(bounce_confirm_pct=0.005, bounce_confirm_window_sec=90)
        assert ev._bounce_confirm_pct == 0.005
        assert ev._bounce_confirm_window_sec == 90

    def test_configure_screening(self):
        ev = TickEventEvaluator()
        ev.configure_screening(bounce_confirm_pct=0.005, bounce_confirm_window_sec=90)
        assert ev._bounce_confirm_pct == 0.005
        assert ev._bounce_confirm_window_sec == 90

    def test_configure_none_keeps_current(self):
        ev = TickEventEvaluator(bounce_confirm_pct=0.005)
        ev.configure_screening(bounce_confirm_pct=None)
        assert ev._bounce_confirm_pct == 0.005

    def test_momentum_guard_default_disabled(self):
        ev = TickEventEvaluator()
        assert ev._bounce_min_recent_60s_pct is None

    def test_momentum_guard_constructor_injection(self):
        ev = TickEventEvaluator(bounce_min_recent_60s_pct=0.0)
        assert ev._bounce_min_recent_60s_pct == 0.0

    def test_momentum_guard_configure_screening(self):
        ev = TickEventEvaluator()
        ev.configure_screening(bounce_min_recent_60s_pct=0.0)
        assert ev._bounce_min_recent_60s_pct == 0.0

    def test_momentum_guard_configure_none_keeps_current(self):
        ev = TickEventEvaluator(bounce_min_recent_60s_pct=0.0)
        ev.configure_screening(bounce_min_recent_60s_pct=None)
        assert ev._bounce_min_recent_60s_pct == 0.0


class TestBounceMomentumGuard:
    """bounce 확인 틱에서 60초 모멘텀(price_change_rate(60s))이 음수면 진입 보류.

    단일 최저틱 +0.5% 반등이 떨어지는 칼날의 데드캣 반등일 수 있어,
    60초 추세가 실제로 flat/up 으로 돌았는지 추가 확인한다.
    2026-06-18 우리기술/대한전선 사례(둘 다 recent_60s 음수에서 진입→손실) 대응.
    """

    def test_negative_momentum_keeps_waiting(self):
        """저점+0.5% 회복했어도 60초 모멘텀 음수면 진입하지 않고 대기 유지."""
        ev = _qualifying_ev(min_recent_60s_pct=0.0)
        _setup_range_bottom(ev, "000010", 10_000)
        _set_day_vwap(ev, "000010", 10_000)
        ev.evaluate_with_reason("000010")  # pending (anchor 10000)
        # 단조 하락 후 단일 틱 반등 — 60초 모멘텀은 여전히 음수
        for px in (9_900, 9_850, 9_800):
            _feed_tick(ev, "000010", px)
            ev.evaluate_with_reason("000010")
        _feed_tick(ev, "000010", 9_850)  # 9800*1.005=9849 → +0.5% 회복
        event, reason, _ = ev.evaluate_with_reason("000010")
        assert event is None, f"60초 모멘텀 음수면 진입 보류해야: {reason}"
        assert "bounce_waiting" in reason
        assert "000010" in ev._bounce_pending  # 대기 유지

    def test_recovered_momentum_enters(self):
        """반등이 이어져 60초 모멘텀이 flat/up 으로 돌면 진입."""
        ev = _qualifying_ev(min_recent_60s_pct=0.0)
        _setup_range_bottom(ev, "000010", 10_000)
        _set_day_vwap(ev, "000010", 10_000)
        ev.evaluate_with_reason("000010")
        _feed_tick(ev, "000010", 9_950)  # 저점 갱신
        ev.evaluate_with_reason("000010")
        # 저점 위로 회복 + 60초 윈도우 최초/최종이 상승(모멘텀 양수)
        _feed_tick(ev, "000010", 10_000)
        event, reason, _ = ev.evaluate_with_reason("000010")
        assert event is not None, f"모멘텀 회복 시 진입해야: {reason}"
        assert event.price == 10_000

    def test_disabled_enters_despite_negative_momentum(self):
        """가드 비활성(None, 기본)이면 음수 모멘텀에서도 기존대로 진입."""
        ev = _qualifying_ev(min_recent_60s_pct=None)
        _setup_range_bottom(ev, "000010", 10_000)
        _set_day_vwap(ev, "000010", 10_000)
        ev.evaluate_with_reason("000010")
        for px in (9_900, 9_850, 9_800):
            _feed_tick(ev, "000010", px)
            ev.evaluate_with_reason("000010")
        _feed_tick(ev, "000010", 9_850)
        event, _, _ = ev.evaluate_with_reason("000010")
        assert event is not None  # 가드 없으면 진입(회귀 가드)


class TestBounceDisabledImmediate:
    def test_pct_zero_enters_immediately(self):
        """bounce_confirm_pct=0 → 현행 즉시 진입(회귀 가드)."""
        ev = _qualifying_ev(bounce_pct=0.0)
        _setup_range_bottom(ev, "000010", 10_000)
        _set_day_vwap(ev, "000010", 10_000)
        event, reason, _ = ev.evaluate_with_reason("000010")
        assert event is not None, f"pct=0은 즉시 진입해야: {reason}"


class TestBouncePending:
    def test_qualifying_signal_defers_to_pending(self):
        """bounce 활성 시 신호 충족해도 즉시 진입 안 하고 대기상태 생성."""
        ev = _qualifying_ev()
        _setup_range_bottom(ev, "000010", 10_000)
        _set_day_vwap(ev, "000010", 10_000)
        event, reason, _ = ev.evaluate_with_reason("000010")
        assert event is None
        assert "bounce_pending" in reason
        assert "000010" in ev._bounce_pending
        assert ev._bounce_pending["000010"]["anchor_min"] == 10_000

    def test_recovery_confirms_entry(self):
        """저점 갱신 후 +0.5% 회복 tick 에서 진입."""
        ev = _qualifying_ev()
        _setup_range_bottom(ev, "000010", 10_000)
        _set_day_vwap(ev, "000010", 10_000)
        ev.evaluate_with_reason("000010")  # pending 생성 (anchor 10000)
        _feed_tick(ev, "000010", 9_950)  # 저점 갱신
        e1, r1, _ = ev.evaluate_with_reason("000010")
        assert e1 is None and "bounce_waiting" in r1
        assert ev._bounce_pending["000010"]["anchor_min"] == 9_950
        # 9950*1.005=9999.75 → 10000 회복이면 확인
        _feed_tick(ev, "000010", 10_000)
        e2, r2, _ = ev.evaluate_with_reason("000010")
        assert e2 is not None, f"+0.5% 회복 → 진입해야: {r2}"
        assert e2.price == 10_000
        assert "range_bottom_entry" in e2.signals and "vwap_reversion_entry" in e2.signals
        assert "000010" not in ev._bounce_pending  # 상태 정리

    def test_window_expiry_skips(self):
        """window 내 미회복이면 진입 skip(칼날 회피)."""
        ev = _qualifying_ev(window_sec=120)
        _setup_range_bottom(ev, "000010", 10_000)
        _set_day_vwap(ev, "000010", 10_000)
        ev.evaluate_with_reason("000010")  # pending
        # start_ts 를 과거로 밀어 window 만료 상황 재현
        ev._bounce_pending["000010"]["start_ts"] = datetime.now(KST) - timedelta(seconds=200)
        _feed_tick(ev, "000010", 9_950)  # 회복 없음
        event, reason, _ = ev.evaluate_with_reason("000010")
        assert event is None
        assert "bounce_expired" in reason
        assert "000010" not in ev._bounce_pending  # skip 후 정리

    def test_anchor_tracks_running_min(self):
        """대기 중 더 빠지면 anchor 가 따라 내려가 더 낮은 곳에서 회복 판정."""
        ev = _qualifying_ev()
        _setup_range_bottom(ev, "000010", 10_000)
        _set_day_vwap(ev, "000010", 10_000)
        ev.evaluate_with_reason("000010")
        for px in (9_900, 9_850, 9_800):
            _feed_tick(ev, "000010", px)
            ev.evaluate_with_reason("000010")
        assert ev._bounce_pending["000010"]["anchor_min"] == 9_800
        # 9800*1.005=9849 → 9850 회복이면 확인
        _feed_tick(ev, "000010", 9_850)
        event, _, _ = ev.evaluate_with_reason("000010")
        assert event is not None
        assert event.price == 9_850  # 저점에서 회복한 더 싼 진입가
