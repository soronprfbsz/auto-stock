"""CandleAggregator 캔들 정렬 계약 테스트.

회귀 방지: `get_candles()`는 최신이 인덱스 0(내림차순)인데 daytrading 엔진이
과거→최신 오름차순으로 오인해 `candles[-1]`(=장 시작 무렵 봉)을 "직전 완성봉"으로
써서 진입이 전면 차단됐다(2026-06-01 3d1dc84 ~ 2026-07-28, 매수 0건).
두 방향 접근자의 계약을 못박아 소비자가 방향을 착각하지 못하게 한다.
"""

from datetime import datetime, timedelta

from app.common.market.timezone import KST
from app.worker.trading.strategy._shared.candle import Candle, CandleAggregator


def _c(minute: int, close: float) -> Candle:
    ts = datetime(2026, 7, 28, 9, 0, tzinfo=KST) + timedelta(minutes=minute)
    return Candle(timestamp=ts, open=close, high=close, low=close, close=close, volume=100)


def _preloaded(closes: list[float]) -> CandleAggregator:
    agg = CandleAggregator(max_candles=200)
    agg.preload([_c(i, c) for i, c in enumerate(closes)])
    return agg


class TestCandleOrderContract:
    def test_get_candles_is_newest_first(self):
        """기존 계약: 인덱스 0이 최신 봉."""
        agg = _preloaded([100, 110, 120])
        assert [c.close for c in agg.get_candles()] == [120, 110, 100]

    def test_get_candles_oldest_first_is_chronological(self):
        """신규 접근자: 과거→최신. candles[-1]이 직전 완성봉이어야 한다."""
        agg = _preloaded([100, 110, 120])
        candles = agg.get_candles_oldest_first()
        assert [c.close for c in candles] == [100, 110, 120]
        assert candles[-1].close == 120

    def test_oldest_first_ordering_matches_timestamps(self):
        """정렬이 timestamp 오름차순과 일치."""
        candles = _preloaded([100, 110, 120]).get_candles_oldest_first()
        assert [c.timestamp for c in candles] == sorted(c.timestamp for c in candles)

    def test_lows_newest_first_slice_gives_recent_candles(self):
        """get_lows()는 최신순 — 최근 3봉 저가는 [:3]이지 [-3:]이 아니다."""
        agg = _preloaded([100, 110, 120, 130, 140])
        assert agg.get_lows()[:3] == [140, 130, 120]
