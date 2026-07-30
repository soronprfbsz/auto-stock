"""'당일 1회 신호'가 진입 없이 소진되던 문제 검증 (2026-07-30 발견).

두 detector 는 **신호를 반환하는 순간** `_triggered` 에 등록한다. 그런데 그 뒤
AI 차단·quality_block·가용자금 부족·주문 실패로 막히면 등록이 해제되지 않아
그 종목은 당일 영구 차단된다(이후 틱은 `*_already_triggered`).

06-01 이후 누적: `vwap_already_triggered` 83 종목-일 중 실제 진입은 3건뿐
(80 소진), `orb` 5 중 1(4 소진). 게다가 VWAP fallback 강화필터는 detector 가
등록한 뒤 엔진이 신호를 버리므로 **신호가 존재하지도 않았는데** 소진된다.

fix: detector 에 `release()` 를 두고, 신호가 진입으로 이어지지 않은 경로에서
엔진이 호출해 소진을 되돌린다(재신호 폭주는 엔진 쪽 쿨다운으로 막는다).
"""

from datetime import datetime, timedelta

from app.common.market.timezone import KST
from app.worker.trading.strategy._shared.candle import Candle
from app.worker.trading.strategy.daytrading.orb_detector import OrbDetector
from app.worker.trading.strategy.daytrading.vwap_pullback import VwapPullbackDetector


def _candle(minute: int, close: float, high: float | None = None, low: float | None = None) -> Candle:
    ts = datetime(2026, 7, 30, 9, 0, tzinfo=KST) + timedelta(minutes=minute)
    return Candle(
        timestamp=ts,
        open=close - 1,  # 종가>시가 → 양봉
        high=high if high is not None else close,
        low=low if low is not None else close,
        close=close,
        volume=100,
    )


class TestOrbRelease:
    def _detector_with_range(self) -> OrbDetector:
        d = OrbDetector(orb_candle_count=3, orb_volume_ratio=1.5)
        d.try_set_range("005930", [_candle(i, 100 + i, high=105, low=95) for i in range(3)])
        return d

    def _breakout(self, d: OrbDetector):
        return d.check_breakout_with_reason(
            "005930",
            current_price=110,
            current_volume=1_000,
            intraday_vwap=100,
            recent_up_candles=3,
            intraday_high=110,
        )

    def test_second_check_is_blocked_without_release(self):
        d = self._detector_with_range()
        assert self._breakout(d)[0] is not None
        signal, reason = self._breakout(d)
        assert signal is None
        assert reason == "orb_already_triggered"

    def test_release_allows_the_stock_to_signal_again(self):
        """진입으로 이어지지 않은 신호는 '1일 1회'를 소진하지 않아야 한다."""
        d = self._detector_with_range()
        assert self._breakout(d)[0] is not None

        d.release("005930")

        signal, reason = self._breakout(d)
        assert signal is not None
        assert reason is None

    def test_release_of_untriggered_stock_is_noop(self):
        d = self._detector_with_range()
        d.release("000660")  # 등록된 적 없음 — 예외 없이 무시
        assert self._breakout(d)[0] is not None


class TestVwapPullbackRelease:
    def _session(self) -> list[Candle]:
        """고점(120) 형성 후 VWAP(100) 부근까지 눌렸다가 재상승하는 하루."""
        rise = [_candle(i, 100 + i * 2, high=100 + i * 2) for i in range(11)]  # 100→120
        fall = [_candle(11 + i, 118 - i * 6, high=118 - i * 6, low=118 - i * 6) for i in range(3)]  # 118→106
        recover = [_candle(14 + i, 100 + i, high=100 + i, low=99) for i in range(3)]
        return rise + fall + recover

    def _check(self, d: VwapPullbackDetector):
        return d.check_with_reason("005930", self._session(), current_price=105, intraday_vwap=100, intraday_low=99)

    def test_second_check_is_blocked_without_release(self):
        d = VwapPullbackDetector({"pullback_volume_ratio": 5.0, "min_recent_up_candles": 1})
        assert self._check(d)[0] is not None
        signal, reason = self._check(d)
        assert signal is None
        assert reason == "vwap_already_triggered"

    def test_release_allows_the_stock_to_signal_again(self):
        """엔진의 fallback 강화필터가 신호를 버린 경우 — 소진되면 안 된다."""
        d = VwapPullbackDetector({"pullback_volume_ratio": 5.0, "min_recent_up_candles": 1})
        assert self._check(d)[0] is not None

        d.release("005930")

        signal, reason = self._check(d)
        assert signal is not None
        assert reason is None

    def test_release_of_untriggered_stock_is_noop(self):
        d = VwapPullbackDetector({"pullback_volume_ratio": 5.0, "min_recent_up_candles": 1})
        d.release("000660")
        assert self._check(d)[0] is not None
