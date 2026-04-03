"""VWAP (Volume Weighted Average Price) 지표"""

from app.worker.trading.strategy.scalping.indicators.base import IndicatorBase

DEFAULT_MIN_BARS = 5
DEFAULT_DEVIATION_THRESHOLD = 2.0


class VwapIndicator(IndicatorBase):
    """VWAP 지표 계산 및 신호 판단

    두 가지 모드:
    - deviation 모드: VWAP 대비 ±N% 이탈 시 매수/매도 신호
    - direction_filter 모드: VWAP 위=매수 허용, 아래=매도 허용 (방향 필터)
    """

    def __init__(
        self,
        min_bars: int = DEFAULT_MIN_BARS,
        deviation_threshold: float = DEFAULT_DEVIATION_THRESHOLD,
        direction_filter: bool = False,
    ) -> None:
        self._min_bars = min_bars
        self._deviation_threshold = deviation_threshold
        self._direction_filter = direction_filter

    @property
    def name(self) -> str:
        return "vwap"

    def calculate(self, prices: list[float], **kwargs) -> dict:
        """VWAP 계산.

        intraday_vwap이 전달되면 장중 누적 VWAP 사용 (권장).
        없으면 캔들 기반으로 계산.
        """
        if not prices:
            return {"vwap": None, "current_price": None, "price_vs_vwap": None, "above_vwap": None}

        current_price = prices[0]

        # 장중 누적 VWAP (엔진에서 계산하여 전달)
        intraday_vwap = kwargs.get("intraday_vwap", 0)
        if intraday_vwap and intraday_vwap > 0:
            vwap = intraday_vwap
        else:
            # 폴백: 캔들 기반 VWAP
            volumes: list[int] = kwargs.get("volumes", [])
            if len(prices) < self._min_bars or len(volumes) < self._min_bars:
                return {"vwap": None, "current_price": None, "price_vs_vwap": None, "above_vwap": None}
            total_pv = sum(p * v for p, v in zip(prices, volumes))
            total_vol = sum(volumes)
            if total_vol == 0:
                return {"vwap": None, "current_price": None, "price_vs_vwap": None, "above_vwap": None}
            vwap = total_pv / total_vol

        deviation_pct = (current_price - vwap) / vwap * 100 if vwap > 0 else 0

        return {
            "vwap": round(vwap, 2),
            "current_price": current_price,
            "price_vs_vwap": round(deviation_pct, 2),
            "above_vwap": current_price > vwap,
        }

    def has_signal(self, result: dict) -> str | None:
        """VWAP 신호 판단

        direction_filter 모드: VWAP 위=buy, 아래=sell (방향 필터)
        deviation 모드: VWAP 대비 ±threshold% 이탈 시 신호
        """
        if self._direction_filter:
            above = result.get("above_vwap")
            if above is None:
                return None
            return "buy" if above else "sell"

        deviation = result.get("price_vs_vwap")
        if deviation is None:
            return None
        if deviation <= -self._deviation_threshold:
            return "buy"
        if deviation >= self._deviation_threshold:
            return "sell"
        return None
