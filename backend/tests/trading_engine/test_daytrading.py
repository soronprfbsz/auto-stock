"""데이트레이딩 전략 단위 테스트"""

import pytest

from app.worker.trading.strategy.daytrading.exit_manager import DayTradingExitManager
from app.worker.trading.strategy.daytrading.orb_detector import OrbDetector
from app.worker.trading.strategy.scalping.candle import Candle


# ── ORB Detector ──────────────────────────────────────────


def _make_candle(high: float, low: float, close: float, volume: int = 1000) -> Candle:
    from datetime import datetime, timezone

    return Candle(
        timestamp=datetime.now(timezone.utc),
        open=close - 1,
        high=high,
        low=low,
        close=close,
        volume=volume,
    )


class TestOrbDetector:
    def test_try_set_range_needs_enough_candles(self):
        orb = OrbDetector(orb_candle_count=5)
        candles = [_make_candle(100, 90, 95) for _ in range(4)]
        assert orb.try_set_range("005930", candles) is False
        assert not orb.has_range("005930")

    def test_try_set_range_sets_correctly(self):
        orb = OrbDetector(orb_candle_count=3)
        candles = [
            _make_candle(high=110, low=95, close=105, volume=1000),
            _make_candle(high=120, low=100, close=115, volume=2000),
            _make_candle(high=105, low=90, close=100, volume=1500),
        ]
        assert orb.try_set_range("005930", candles) is True
        rng = orb.get_range("005930")
        assert rng is not None
        assert rng[0] == 120  # or_high
        assert rng[1] == 90  # or_low
        assert rng[2] == 1500  # avg_volume

    def test_try_set_range_idempotent(self):
        orb = OrbDetector(orb_candle_count=3)
        candles = [_make_candle(110, 90, 100) for _ in range(3)]
        assert orb.try_set_range("005930", candles) is True
        assert orb.try_set_range("005930", candles) is False  # 이미 설정됨

    def test_breakout_triggers_on_valid_signal(self):
        orb = OrbDetector(orb_candle_count=3, orb_volume_ratio=1.5)
        candles = [_make_candle(100, 90, 95, volume=1000) for _ in range(3)]
        orb.try_set_range("005930", candles)

        signal = orb.check_breakout(
            stock_code="005930",
            current_price=105,  # > or_high(100)
            current_volume=2000,  # >= 1000 * 1.5
            intraday_vwap=98,  # < current_price
            recent_up_candles=2,
            spread_pct=0.005,
            intraday_high=105,
        )
        assert signal is not None
        assert signal.or_high == 100
        assert signal.breakout_price == 105

    def test_breakout_blocked_below_or_high(self):
        orb = OrbDetector(orb_candle_count=3)
        candles = [_make_candle(100, 90, 95) for _ in range(3)]
        orb.try_set_range("005930", candles)

        signal = orb.check_breakout(
            stock_code="005930",
            current_price=99,  # <= or_high(100)
            current_volume=2000,
            intraday_vwap=95,
            recent_up_candles=2,
            spread_pct=0.005,
            intraday_high=100,
        )
        assert signal is None

    def test_breakout_blocked_below_vwap(self):
        orb = OrbDetector(orb_candle_count=3)
        candles = [_make_candle(100, 90, 95, volume=1000) for _ in range(3)]
        orb.try_set_range("005930", candles)

        signal = orb.check_breakout(
            stock_code="005930",
            current_price=105,
            current_volume=2000,
            intraday_vwap=110,  # > current_price → VWAP 아래
            recent_up_candles=2,
            spread_pct=0.005,
            intraday_high=105,
        )
        assert signal is None

    def test_breakout_triggers_only_once(self):
        orb = OrbDetector(orb_candle_count=3, orb_volume_ratio=1.0)
        candles = [_make_candle(100, 90, 95, volume=1000) for _ in range(3)]
        orb.try_set_range("005930", candles)

        s1 = orb.check_breakout(
            "005930", 105, 2000, 98, 2, 0.005, 105,
        )
        assert s1 is not None

        s2 = orb.check_breakout(
            "005930", 110, 3000, 98, 2, 0.005, 110,
        )
        assert s2 is None  # 이미 트리거됨

    def test_reset_daily_clears_state(self):
        orb = OrbDetector(orb_candle_count=3)
        candles = [_make_candle(100, 90, 95) for _ in range(3)]
        orb.try_set_range("005930", candles)
        assert orb.has_range("005930")

        orb.reset_daily()
        assert not orb.has_range("005930")


# ── Exit Manager ──────────────────────────────────────────


class TestDayTradingExitManager:
    def test_stop_loss_triggers(self):
        em = DayTradingExitManager({"stop_loss_pct": -0.022})
        em.record_entry("005930", 10000)

        signal = em.check_exit("005930", 9770, 10000)  # -2.3%
        assert signal is not None
        assert signal.reason == "stop_loss"

    def test_stop_loss_not_triggered_above_threshold(self):
        em = DayTradingExitManager({"stop_loss_pct": -0.022})
        em.record_entry("005930", 10000)

        signal = em.check_exit("005930", 9800, 10000)  # -2.0%
        assert signal is None

    def test_partial_take_profit(self):
        em = DayTradingExitManager({
            "take_profit_1_pct": 0.025,
            "take_profit_1_ratio": 0.5,
        })
        em.record_entry("005930", 10000)

        signal = em.check_exit("005930", 10260, 10000)  # +2.6%
        assert signal is not None
        assert signal.reason == "partial_tp"
        assert signal.sell_ratio == 0.5

    def test_full_take_profit(self):
        em = DayTradingExitManager({
            "take_profit_1_pct": 0.025,
            "take_profit_2_pct": 0.045,
        })
        em.record_entry("005930", 10000)
        # 1차 익절 먼저 트리거
        em.check_exit("005930", 10260, 10000)

        # 2차 익절
        signal = em.check_exit("005930", 10460, 10000)  # +4.6%
        assert signal is not None
        assert signal.reason == "full_tp"

    def test_vwap_exit_with_low_breach(self):
        em = DayTradingExitManager()
        em.record_entry("005930", 10000)
        em.update_candle_low("005930", [9900, 9870, 9850])

        # -1.5% (손절 -2.2% 미도달) + VWAP 아래 + 직전 저점(9850) 이탈
        signal = em.check_exit("005930", 9840, 10000, intraday_vwap=9900)
        assert signal is not None
        assert signal.reason == "vwap_exit"

    def test_reset_daily(self):
        em = DayTradingExitManager()
        em.record_entry("005930", 10000)
        em.reset_daily()

        # 진입 기록이 없으므로 빠른 실패 체크 안 됨
        signal = em.check_exit("005930", 9800, 10000)
        assert signal is None or signal.reason == "stop_loss"
