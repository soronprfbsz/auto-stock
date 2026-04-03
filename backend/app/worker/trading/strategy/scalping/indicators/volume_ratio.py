"""거래량 비율 지표 (현재 거래량 / 이동평균 거래량)"""

from app.worker.trading.strategy.scalping.indicators.base import IndicatorBase

DEFAULT_MA_PERIOD = 20
DEFAULT_THRESHOLD = 3.0


class VolumeRatioIndicator(IndicatorBase):
    """거래량 비율 지표 계산 및 신호 판단"""

    def __init__(
        self,
        ma_period: int = DEFAULT_MA_PERIOD,
        threshold: float = DEFAULT_THRESHOLD,
    ) -> None:
        self._ma_period = ma_period
        self._threshold = threshold

    @property
    def name(self) -> str:
        return "volume_ratio"

    def calculate(self, prices: list[float], **kwargs) -> dict:
        """거래량 비율 계산. volumes 키워드 인수 필요"""
        volumes: list[int] = kwargs.get("volumes", [])
        if len(volumes) < self._ma_period + 1:
            return {
                "volume_ratio": None,
                "volume_ma": None,
                "current_volume": None,
                "threshold": self._threshold,
            }

        current_volume = volumes[0]
        ma_volumes = volumes[1 : self._ma_period + 1]
        volume_ma = sum(ma_volumes) / len(ma_volumes) if ma_volumes else 0
        ratio = current_volume / volume_ma if volume_ma > 0 else 0

        return {
            "volume_ratio": round(ratio, 2),
            "volume_ma": round(volume_ma, 2),
            "current_volume": current_volume,
            "threshold": self._threshold,
        }

    def has_signal(self, result: dict) -> str | None:
        """거래량 급증 시 매수 신호 판단"""
        ratio = result.get("volume_ratio")
        threshold = result.get("threshold", self._threshold)
        if ratio is None:
            return None
        if ratio >= threshold:
            return "buy"
        return None
