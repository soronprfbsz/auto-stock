"""이동평균선 (SMA, EMA) 지표"""

from app.worker.trading.strategy.scalping.indicators.base import IndicatorBase


class MovingAverageIndicator(IndicatorBase):
    """이동평균선 지표 (SMA 20, 60)"""

    def __init__(self, short_period: int = 20, long_period: int = 60) -> None:
        self._short = short_period
        self._long = long_period

    @property
    def name(self) -> str:
        return "moving_average"

    def calculate(self, prices: list[float], **kwargs) -> dict:
        reversed_prices = list(reversed(prices))
        result: dict = {"sma_short": None, "sma_long": None, "short_period": self._short, "long_period": self._long}

        if len(reversed_prices) >= self._short:
            result["sma_short"] = round(sum(reversed_prices[-self._short:]) / self._short, 2)
        if len(reversed_prices) >= self._long:
            result["sma_long"] = round(sum(reversed_prices[-self._long:]) / self._long, 2)

        return result

    def has_signal(self, result: dict) -> str | None:
        sma_short = result.get("sma_short")
        sma_long = result.get("sma_long")
        if sma_short is None or sma_long is None:
            return None
        # 골든크로스
        if sma_short > sma_long:
            return "buy"
        # 데드크로스
        if sma_short < sma_long:
            return "sell"
        return None
