"""볼린저 밴드 지표"""

import math

from app.worker.trading.strategy.scalping.indicators.base import IndicatorBase


class BollingerBandIndicator(IndicatorBase):
    """볼린저 밴드 (20일 기준, 2 표준편차)"""

    def __init__(self, period: int = 20, num_std: float = 2.0) -> None:
        self._period = period
        self._num_std = num_std

    @property
    def name(self) -> str:
        return "bollinger"

    def calculate(self, prices: list[float], **kwargs) -> dict:
        if len(prices) < self._period:
            return {"upper": None, "middle": None, "lower": None, "bandwidth": None, "current": None}

        # prices[0] = 최신가 (CandleAggregator 규약)
        current = prices[0]
        reversed_prices = list(reversed(prices))
        recent = reversed_prices[-self._period:]
        middle = sum(recent) / self._period
        variance = sum((p - middle) ** 2 for p in recent) / self._period
        std = math.sqrt(variance)

        upper = middle + self._num_std * std
        lower = middle - self._num_std * std
        bandwidth = (upper - lower) / middle * 100 if middle > 0 else 0

        return {
            "upper": round(upper, 2),
            "middle": round(middle, 2),
            "lower": round(lower, 2),
            "bandwidth": round(bandwidth, 2),
            "current": current,
        }

    def has_signal(self, result: dict) -> str | None:
        """현재가가 하단 이하: buy, 상단 이상: sell"""
        current = result.get("current")
        lower = result.get("lower")
        upper = result.get("upper")
        if current is None or lower is None or upper is None:
            return None
        if current <= lower:
            return "buy"
        if current >= upper:
            return "sell"
        return None
