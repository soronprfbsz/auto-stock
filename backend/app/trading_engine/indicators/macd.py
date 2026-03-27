"""MACD (Moving Average Convergence Divergence) 지표"""

from app.trading_engine.indicators.base import IndicatorBase


def _ema(values: list[float], period: int) -> list[float]:
    """지수이동평균 계산"""
    if not values or len(values) < period:
        return []
    multiplier = 2.0 / (period + 1)
    ema_values = [sum(values[:period]) / period]
    for i in range(period, len(values)):
        ema_values.append(values[i] * multiplier + ema_values[-1] * (1 - multiplier))
    return ema_values


class MacdIndicator(IndicatorBase):
    """MACD 지표 계산 및 신호 판단"""

    def __init__(self, fast: int = 12, slow: int = 26, signal: int = 9) -> None:
        self._fast = fast
        self._slow = slow
        self._signal = signal

    @property
    def name(self) -> str:
        return "macd"

    def calculate(self, prices: list[float], **kwargs) -> dict:
        if len(prices) < self._slow + self._signal:
            return {"macd": None, "macd_signal": None, "macd_histogram": None}

        reversed_prices = list(reversed(prices))

        fast_ema = _ema(reversed_prices, self._fast)
        slow_ema = _ema(reversed_prices, self._slow)

        # MACD line = fast EMA - slow EMA (길이 맞추기)
        offset = self._slow - self._fast
        macd_line = [
            fast_ema[i + offset] - slow_ema[i]
            for i in range(len(slow_ema))
        ]

        if len(macd_line) < self._signal:
            return {"macd": None, "macd_signal": None, "macd_histogram": None}

        signal_line = _ema(macd_line, self._signal)

        macd_val = macd_line[-1]
        signal_val = signal_line[-1]
        histogram = macd_val - signal_val

        return {
            "macd": round(macd_val, 2),
            "macd_signal": round(signal_val, 2),
            "macd_histogram": round(histogram, 2),
        }

    def has_signal(self, result: dict) -> str | None:
        macd = result.get("macd")
        signal = result.get("macd_signal")
        histogram = result.get("macd_histogram")
        if macd is None or signal is None or histogram is None:
            return None
        # 골든크로스 (MACD가 시그널 상향 돌파)
        if histogram > 0 and abs(histogram) < abs(macd) * 0.1:
            return "buy"
        # 데드크로스 (MACD가 시그널 하향 돌파)
        if histogram < 0 and abs(histogram) < abs(macd) * 0.1:
            return "sell"
        return None
