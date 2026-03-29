"""VWAP (Volume Weighted Average Price) 지표"""

from app.trading_engine.indicators.base import IndicatorBase

DEFAULT_MIN_BARS = 5
DEFAULT_DEVIATION_THRESHOLD = 2.0


class VwapIndicator(IndicatorBase):
    """VWAP 지표 계산 및 신호 판단"""

    def __init__(
        self,
        min_bars: int = DEFAULT_MIN_BARS,
        deviation_threshold: float = DEFAULT_DEVIATION_THRESHOLD,
    ) -> None:
        self._min_bars = min_bars
        self._deviation_threshold = deviation_threshold

    @property
    def name(self) -> str:
        return "vwap"

    def calculate(self, prices: list[float], **kwargs) -> dict:
        """VWAP 계산. volumes 키워드 인수 필요"""
        volumes: list[int] = kwargs.get("volumes", [])
        if len(prices) < self._min_bars or len(volumes) < self._min_bars:
            return {"vwap": None, "current_price": None, "price_vs_vwap": None}

        total_pv = sum(p * v for p, v in zip(prices, volumes))
        total_vol = sum(volumes)

        if total_vol == 0:
            return {"vwap": None, "current_price": None, "price_vs_vwap": None}

        vwap = total_pv / total_vol
        current_price = prices[0]
        deviation_pct = (current_price - vwap) / vwap * 100 if vwap > 0 else 0

        return {
            "vwap": round(vwap, 2),
            "current_price": current_price,
            "price_vs_vwap": round(deviation_pct, 2),
        }

    def has_signal(self, result: dict) -> str | None:
        """VWAP 대비 편차로 매매 신호 판단"""
        deviation = result.get("price_vs_vwap")
        if deviation is None:
            return None
        if deviation <= -self._deviation_threshold:
            return "buy"
        if deviation >= self._deviation_threshold:
            return "sell"
        return None
