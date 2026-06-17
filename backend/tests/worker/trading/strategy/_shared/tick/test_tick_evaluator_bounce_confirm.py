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


def _qualifying_ev(bounce_pct: float = 0.005, window_sec: int = 120) -> TickEventEvaluator:
    return TickEventEvaluator(
        entry_mode="range_and_vwap",
        vwap_max_gap_pct=0.002,
        bounce_confirm_pct=bounce_pct,
        bounce_confirm_window_sec=window_sec,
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
