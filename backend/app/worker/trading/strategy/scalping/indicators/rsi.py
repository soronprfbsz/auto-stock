"""RSI (Relative Strength Index) 지표"""

from app.worker.trading.strategy.scalping.indicators.base import IndicatorBase

DEFAULT_PERIOD = 14
DEFAULT_OVERSOLD = 30.0
DEFAULT_OVERBOUGHT = 70.0


class RsiIndicator(IndicatorBase):
    """RSI 지표 계산 및 신호 판단"""

    def __init__(
        self,
        period: int = DEFAULT_PERIOD,
        oversold: float = DEFAULT_OVERSOLD,
        overbought: float = DEFAULT_OVERBOUGHT,
    ) -> None:
        self._period = period
        self._oversold = oversold
        self._overbought = overbought

    @property
    def name(self) -> str:
        return "rsi"

    def calculate(self, prices: list[float], **kwargs) -> dict:
        """RSI 계산"""
        if len(prices) < self._period + 1:
            return {"rsi": None, "period": self._period}

        reversed_prices = list(reversed(prices))
        gains = []
        losses = []
        for i in range(1, len(reversed_prices)):
            diff = reversed_prices[i] - reversed_prices[i - 1]
            gains.append(max(diff, 0))
            losses.append(max(-diff, 0))

        if len(gains) < self._period:
            return {"rsi": None, "period": self._period}

        avg_gain = sum(gains[:self._period]) / self._period
        avg_loss = sum(losses[:self._period]) / self._period

        for i in range(self._period, len(gains)):
            avg_gain = (avg_gain * (self._period - 1) + gains[i]) / self._period
            avg_loss = (avg_loss * (self._period - 1) + losses[i]) / self._period

        if avg_loss == 0:
            rsi = 100.0
        else:
            rs = avg_gain / avg_loss
            rsi = 100.0 - (100.0 / (1.0 + rs))

        return {"rsi": round(rsi, 2), "period": self._period}

    def has_signal(self, result: dict) -> str | None:
        rsi = result.get("rsi")
        if rsi is None:
            return None
        if rsi <= self._oversold:
            return "buy"
        if rsi >= self._overbought:
            return "sell"
        return None
