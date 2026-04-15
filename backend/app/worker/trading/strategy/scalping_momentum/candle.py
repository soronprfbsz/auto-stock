"""5분봉 aggregator — 틱 → 5분봉.

scalping/candle.py (1분봉) 를 참고해 5분 단위로 변경한 전용 구현.
scalping/candle.py 는 수정 금지이므로 복사/변형.

당일 누적 VWAP 도 함께 유지해 EntryRuleEvaluator 가 바로 사용할 수 있다.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.common.market.timezone import KST


@dataclass
class Candle5m:
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: int


def _slot_key(now: datetime) -> str:
    """5분 경계에 맞춘 슬롯 키 (예: 09:35 = '09:35', 09:36 = '09:35')."""
    minute = (now.minute // 5) * 5
    return f"{now.hour:02d}:{minute:02d}"


def _slot_start(now: datetime) -> datetime:
    minute = (now.minute // 5) * 5
    return now.replace(minute=minute, second=0, microsecond=0)


class FiveMinuteAggregator:
    """틱 데이터를 5분봉으로 집계. 당일 누적 VWAP 병행."""

    def __init__(self, max_candles: int = 200) -> None:
        self._max = max_candles
        self._candles: list[Candle5m] = []
        self._current: Candle5m | None = None
        self._current_slot: str = ""
        self._cum_pv: float = 0.0
        self._cum_vol: int = 0

    def update(self, price: float, volume: int = 0) -> Candle5m | None:
        """틱 반영. 슬롯이 바뀌었으면 직전 5분봉을 확정해 반환."""
        now = datetime.now(KST)
        slot_key = _slot_key(now)
        completed: Candle5m | None = None

        if volume > 0:
            self._cum_pv += price * volume
            self._cum_vol += volume

        if slot_key != self._current_slot:
            if self._current is not None:
                self._candles.append(self._current)
                if len(self._candles) > self._max:
                    self._candles = self._candles[-self._max :]
                completed = self._current
            self._current = Candle5m(
                timestamp=_slot_start(now),
                open=price,
                high=price,
                low=price,
                close=price,
                volume=volume,
            )
            self._current_slot = slot_key
        else:
            if self._current is not None:
                self._current.high = max(self._current.high, price)
                self._current.low = min(self._current.low, price)
                self._current.close = price
                self._current.volume += volume

        return completed

    def preload(self, candles: list[Candle5m]) -> None:
        """과거 5분봉 seed. 오름차순(과거→최신) 필요."""
        self._candles = candles[-self._max :] if len(candles) > self._max else list(candles)
        for c in self._candles:
            self._cum_pv += c.close * c.volume
            self._cum_vol += c.volume
        if self._candles:
            last = self._candles[-1]
            self._current_slot = _slot_key(last.timestamp)

    def reset_intraday(self) -> None:
        self._candles.clear()
        self._current = None
        self._current_slot = ""
        self._cum_pv = 0.0
        self._cum_vol = 0

    def get_closes(self) -> list[float]:
        return [c.close for c in self._candles]

    def get_opens(self) -> list[float]:
        return [c.open for c in self._candles]

    def get_highs(self) -> list[float]:
        return [c.high for c in self._candles]

    def get_lows(self) -> list[float]:
        return [c.low for c in self._candles]

    def get_volumes(self) -> list[int]:
        return [c.volume for c in self._candles]

    def intraday_vwap(self) -> float | None:
        if self._cum_vol <= 0:
            return None
        return self._cum_pv / self._cum_vol

    @property
    def last_candle(self) -> Candle5m | None:
        return self._candles[-1] if self._candles else None

    @property
    def candle_count(self) -> int:
        return len(self._candles)
