"""ATR (Average True Range) 지표 - 변동성 측정"""

from app.worker.trading.strategy.scalping.indicators.base import IndicatorBase

DEFAULT_PERIOD = 14


class AtrIndicator(IndicatorBase):
    """ATR 지표 계산 (ExitManager에서 변동성 측정용으로 사용)"""

    def __init__(self, period: int = DEFAULT_PERIOD) -> None:
        self._period = period

    @property
    def name(self) -> str:
        return "atr"

    def calculate(self, prices: list[float], **kwargs) -> dict:
        """ATR 계산. highs, lows 키워드 인수 필요"""
        highs: list[float] = kwargs.get("highs", [])
        lows: list[float] = kwargs.get("lows", [])

        if len(prices) < self._period + 1 or len(highs) < self._period + 1 or len(lows) < self._period + 1:
            return {"atr": None, "period": self._period}

        true_ranges = []
        for i in range(len(prices) - 1):
            high_low = highs[i] - lows[i]
            high_close = abs(highs[i] - prices[i + 1])
            low_close = abs(lows[i] - prices[i + 1])
            true_ranges.append(max(high_low, high_close, low_close))

        if len(true_ranges) < self._period:
            return {"atr": None, "period": self._period}

        # 초기 단순 평균
        atr = sum(true_ranges[: self._period]) / self._period

        # Wilder's smoothing
        for i in range(self._period, len(true_ranges)):
            atr = (atr * (self._period - 1) + true_ranges[i]) / self._period

        return {"atr": round(atr, 2), "period": self._period}

    def has_signal(self, result: dict) -> str | None:
        """ATR은 신호 생성 없음 (ExitManager에서 변동성 지표로 활용)"""
        return None
