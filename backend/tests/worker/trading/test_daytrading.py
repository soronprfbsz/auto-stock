"""데이트레이딩 전략 단위 테스트"""

from datetime import datetime, timedelta, timezone

from app.worker.trading.strategy.daytrading.exit_manager import DayTradingExitManager
from app.worker.trading.strategy.daytrading.orb_detector import OrbDetector
from app.worker.trading.strategy.daytrading.vwap_pullback import VwapPullbackDetector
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
            "005930",
            105,
            2000,
            98,
            2,
            0.005,
            105,
        )
        assert s1 is not None

        s2 = orb.check_breakout(
            "005930",
            110,
            3000,
            98,
            2,
            0.005,
            110,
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
        em = DayTradingExitManager(
            {
                "take_profit_1_pct": 0.025,
                "take_profit_1_ratio": 0.5,
            }
        )
        em.record_entry("005930", 10000)

        signal = em.check_exit("005930", 10260, 10000)  # +2.6%
        assert signal is not None
        assert signal.reason == "partial_tp"
        assert signal.sell_ratio == 0.5

    def test_full_take_profit(self):
        em = DayTradingExitManager(
            {
                "take_profit_1_pct": 0.025,
                "take_profit_2_pct": 0.045,
            }
        )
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

        # Fix D (2026-04-27): 그레이스 5분 + 봉 단위 confirm 2개 도입.
        # 그레이스 통과 + 두 개의 다른 분에서 호출하여 vwap_exit 발동.
        base = datetime.now(timezone.utc) + timedelta(minutes=6)
        em.check_exit("005930", 9840, 10000, intraday_vwap=9900, now=base)
        signal = em.check_exit("005930", 9840, 10000, intraday_vwap=9900, now=base + timedelta(minutes=1))
        assert signal is not None
        assert signal.reason == "vwap_exit"

    def test_reset_daily(self):
        em = DayTradingExitManager()
        em.record_entry("005930", 10000)
        em.reset_daily()

        # 진입 기록이 없으므로 빠른 실패 체크 안 됨
        signal = em.check_exit("005930", 9800, 10000)
        assert signal is None or signal.reason == "stop_loss"

    def test_atr_stop_loss_tighter_than_fixed(self):
        """ATR 손절이 고정 손절보다 좁을 때 → wider 정책으로 고정(더 넓은) 채택.

        2026-05 정책 전환: narrower → wider. 변동성 큰 종목 일시 후퇴 흡수가 목적.
        ATR 가 작아 ATR 손절이 고정보다 위에 있으면 고정(-2.2%) 가 채택되어
        평소와 같은 손절 깊이 유지.
        """
        em = DayTradingExitManager(
            {
                "stop_loss_pct": -0.022,
                "stop_loss_atr_multiplier": 1.5,
            }
        )
        em.record_entry("005930", 10000)
        # ATR=100 → ATR 손절 9850 (-1.5%, 좁음). 고정 9780 (-2.2%, 넓음). wider=9780.
        # 9800: 9780 위 → SL 미발동
        sig1 = em.check_exit("005930", 9800, 10000, atr=100)
        assert sig1 is None
        # 9770: 9780 아래 → SL 발동
        sig2 = em.check_exit("005930", 9770, 10000, atr=100)
        assert sig2 is not None and sig2.reason == "stop_loss"

    def test_atr_stop_loss_wider_than_fixed(self):
        """ATR 손절이 고정 손절보다 넓을 때 → wider 정책으로 ATR(더 넓은) 채택.

        변동성 큰 종목: ATR 가 커서 ATR 손절이 고정보다 아래(더 깊은 손절)에 위치 →
        ATR 채택. 일시 후퇴를 흡수해 회복 기회 확보 (운영 데이터 #9 대응).
        """
        em = DayTradingExitManager(
            {
                "stop_loss_pct": -0.022,
                "stop_loss_atr_multiplier": 1.5,
            }
        )
        em.record_entry("005930", 10000)
        # ATR=200 → ATR 손절 9700 (-3%, 넓음). 고정 9780 (-2.2%, 좁음). wider=9700.
        # 9750: 9700 위 → SL 미발동 (이전 narrower 정책에선 9780 적용으로 발동했었음)
        sig1 = em.check_exit("005930", 9750, 10000, atr=200)
        assert sig1 is None
        # 9690: 9700 아래 → SL 발동
        sig2 = em.check_exit("005930", 9690, 10000, atr=200)
        assert sig2 is not None and sig2.reason == "stop_loss"


# ── VWAP Pullback Detector ────────────────────────────────


class TestVwapPullbackDetector:
    def _make_candles(self, prices: list[tuple[float, float, float, int]]) -> list[Candle]:
        """(high, low, close, volume) 튜플 리스트에서 Candle 리스트 생성."""
        from datetime import datetime, timezone

        return [
            Candle(
                timestamp=datetime.now(timezone.utc),
                open=close - 1,
                high=high,
                low=low,
                close=close,
                volume=vol,
            )
            for high, low, close, vol in prices
        ]

    def test_vwap_pullback_triggers_on_valid_pattern(self):
        det = VwapPullbackDetector({"vwap_range_pct": 0.003, "pullback_volume_ratio": 0.5})

        # 상승 구간 (고거래량) → 고점 → 눌림 구간 (저거래량) → 재상승
        candles = self._make_candles(
            [
                (1020, 1000, 1010, 5000),  # 상승
                (1040, 1010, 1035, 6000),  # 상승
                (1060, 1030, 1055, 7000),  # 상승
                (1080, 1050, 1075, 8000),  # 고점
                (1070, 1040, 1045, 2000),  # 눌림 시작
                (1050, 1020, 1025, 1500),  # 눌림 (VWAP 근처)
                (1040, 1015, 1020, 1000),  # 눌림 최저점
                (1035, 1018, 1030, 1200),  # 반등 시작
                (1045, 1025, 1040, 2000),  # 반등 양봉
                (1055, 1035, 1050, 2500),  # 반등 양봉
            ]
        )

        signal = det.check(
            stock_code="005930",
            candles=candles,
            current_price=1050,
            intraday_vwap=1040,  # 현재가 > VWAP
            intraday_low=1015,
        )
        assert signal is not None
        assert signal.swing_high == 1080

    def test_vwap_pullback_blocked_below_vwap(self):
        det = VwapPullbackDetector()
        candles = self._make_candles(
            [
                (1080, 1050, 1075, 8000),
                (1070, 1040, 1045, 2000),
                (1050, 1020, 1025, 1500),
            ]
            + [(1040, 1015, 1020, 1000)] * 7
        )

        signal = det.check(
            stock_code="005930",
            candles=candles,
            current_price=1030,
            intraday_vwap=1040,  # 현재가 < VWAP
            intraday_low=1015,
        )
        assert signal is None

    def test_vwap_pullback_triggers_only_once(self):
        det = VwapPullbackDetector({"vwap_range_pct": 0.01, "pullback_volume_ratio": 0.8})
        # 상승 3봉(고거래량) → 고점 → 눌림 3봉(저거래량) → 재상승 4봉(양봉)
        candles = self._make_candles(
            [
                (1040, 1010, 1035, 5000),  # 상승
                (1060, 1030, 1055, 6000),  # 상승
                (1080, 1050, 1075, 7000),  # 고점 (idx=2)
                (1050, 1020, 1025, 500),  # 눌림
                (1045, 1018, 1022, 400),  # 눌림
                (1042, 1015, 1020, 300),  # 눌림 최저
                (1048, 1025, 1045, 2000),  # 재상승 양봉
                (1055, 1035, 1050, 2500),  # 재상승 양봉
                (1058, 1040, 1055, 2500),  # 재상승 양봉
                (1060, 1045, 1058, 2500),  # 재상승 양봉
            ]
        )
        s1 = det.check("005930", candles, 1058, 1040, 1015)
        assert s1 is not None
        s2 = det.check("005930", candles, 1060, 1040, 1015)
        assert s2 is None
