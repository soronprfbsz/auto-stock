"""틱 데이터 → 1분봉 캔들 변환기"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))


@dataclass
class Candle:
    """1분봉 캔들"""
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: int


class CandleAggregator:
    """틱 데이터를 1분봉 캔들로 집계한다.

    사용법:
        agg = CandleAggregator(max_candles=200)
        new_candle = agg.update(price=1000, volume=50)
        if new_candle:
            # 직전 분봉이 확정됨
        candles = agg.get_candles()  # 확정된 캔들 목록
    """

    def __init__(self, max_candles: int = 200) -> None:
        self._max = max_candles
        self._candles: list[Candle] = []
        # 현재 진행 중인 (미확정) 캔들
        self._current: Candle | None = None
        self._current_minute: str = ""
        # 장중 누적 VWAP 계산용
        self._cum_pv: float = 0.0  # 누적 (가격 × 거래량)
        self._cum_vol: int = 0     # 누적 거래량

    def update(self, price: float, volume: int = 0) -> Candle | None:
        """틱 데이터를 받아 캔들을 업데이트한다.

        Returns:
            직전 분봉이 확정되면 해당 Candle, 아니면 None
        """
        now = datetime.now(KST)
        minute_key = now.strftime("%H:%M")
        completed = None

        # 누적 VWAP 업데이트
        if volume > 0:
            self._cum_pv += price * volume
            self._cum_vol += volume

        if minute_key != self._current_minute:
            # 분이 바뀜 → 이전 캔들 확정
            if self._current is not None:
                self._candles.append(self._current)
                if len(self._candles) > self._max:
                    self._candles = self._candles[-self._max:]
                completed = self._current

            # 새 캔들 시작
            self._current = Candle(
                timestamp=now.replace(second=0, microsecond=0),
                open=price,
                high=price,
                low=price,
                close=price,
                volume=volume,
            )
            self._current_minute = minute_key
        else:
            # 같은 분 → 현재 캔들 업데이트
            if self._current is not None:
                self._current.high = max(self._current.high, price)
                self._current.low = min(self._current.low, price)
                self._current.close = price
                self._current.volume += volume

        return completed

    def get_candles(self) -> list[Candle]:
        """확정된 캔들 목록 (최신이 인덱스 0)"""
        return list(reversed(self._candles))

    def get_closes(self) -> list[float]:
        """확정된 캔들 종가 목록 (최신이 인덱스 0)"""
        return [c.close for c in reversed(self._candles)]

    def get_highs(self) -> list[float]:
        return [c.high for c in reversed(self._candles)]

    def get_lows(self) -> list[float]:
        return [c.low for c in reversed(self._candles)]

    def get_volumes(self) -> list[int]:
        return [c.volume for c in reversed(self._candles)]

    def get_intraday_vwap(self) -> float:
        """장중 누적 VWAP (장 시작부터 현재까지)"""
        if self._cum_vol <= 0:
            return 0.0
        return self._cum_pv / self._cum_vol

    def reset_intraday(self) -> None:
        """장 시작 시 호출 — 누적 VWAP 초기화"""
        self._cum_pv = 0.0
        self._cum_vol = 0
        self._candles.clear()
        self._current = None
        self._current_minute = ""

    @property
    def current_candle(self) -> Candle | None:
        """현재 진행 중인 (미확정) 캔들"""
        return self._current

    @property
    def candle_count(self) -> int:
        """확정된 캔들 수"""
        return len(self._candles)
