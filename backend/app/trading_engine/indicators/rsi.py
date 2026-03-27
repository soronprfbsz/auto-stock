"""RSI (Relative Strength Index) 지표"""

from app.trading_engine.indicators.base import IndicatorBase

DEFAULT_PERIOD = 14
OVERSOLD_THRESHOLD = 30.0
OVERBOUGHT_THRESHOLD = 70.0


class RsiIndicator(IndicatorBase):
    """RSI 지표 계산 및 신호 판단"""

    def __init__(self, period: int = DEFAULT_PERIOD) -> None:
        self._period = period

    @property
    def name(self) -> str:
        return "rsi"

    def calculate(self, prices: list[float], **kwargs) -> dict:
        """RSI 계산"""
        if len(prices) < self._period + 1:
            return {"rsi": None, "period": self._period}

        # 가격 변동 계산 (최신→과거이므로 reverse)
        reversed_prices = list(reversed(prices))
        gains = []
        losses = []
        for i in range(1, len(reversed_prices)):
            diff = reversed_prices[i] - reversed_prices[i - 1]
            gains.append(max(diff, 0))
            losses.append(max(-diff, 0))

        if len(gains) < self._period:
            return {"rsi": None, "period": self._period}

        # 초기 평균
        avg_gain = sum(gains[:self._period]) / self._period
        avg_loss = sum(losses[:self._period]) / self._period

        # EMA 방식으로 이후 값 계산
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
        if rsi <= OVERSOLD_THRESHOLD:
            return "buy"
        if rsi >= OVERBOUGHT_THRESHOLD:
            return "sell"
        return None
