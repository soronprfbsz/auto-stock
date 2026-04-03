"""지표 등록/일괄 계산 관리 (OCP: 새 지표 추가 시 등록만 하면 됨)"""

from app.worker.trading.strategy.scalping.indicators.atr import AtrIndicator
from app.worker.trading.strategy.scalping.indicators.base import IndicatorBase
from app.worker.trading.strategy.scalping.indicators.bollinger import BollingerBandIndicator
from app.worker.trading.strategy.scalping.indicators.macd import MacdIndicator
from app.worker.trading.strategy.scalping.indicators.moving_average import MovingAverageIndicator
from app.worker.trading.strategy.scalping.indicators.rsi import RsiIndicator
from app.worker.trading.strategy.scalping.indicators.volume_ratio import VolumeRatioIndicator
from app.worker.trading.strategy.scalping.indicators.vwap import VwapIndicator

INDICATOR_CLASSES: dict[str, type[IndicatorBase]] = {
    "rsi": RsiIndicator,
    "macd": MacdIndicator,
    "moving_average": MovingAverageIndicator,
    "bollinger": BollingerBandIndicator,
    "vwap": VwapIndicator,
    "volume_ratio": VolumeRatioIndicator,
    "atr": AtrIndicator,
}


class IndicatorRegistry:
    """기술적 지표 레지스트리"""

    def __init__(self) -> None:
        self._indicators: list[IndicatorBase] = []

    def register(self, indicator: IndicatorBase) -> None:
        self._indicators.append(indicator)

    def calculate_all(self, prices: list[float], **kwargs) -> dict:
        """등록된 모든 지표를 일괄 계산"""
        results: dict = {}
        for indicator in self._indicators:
            results[indicator.name] = indicator.calculate(prices, **kwargs)
        return results

    def detect_signals(self, prices: list[float], **kwargs) -> list[dict]:
        """모든 지표에서 매매 신호 탐지"""
        signals: list[dict] = []
        for indicator in self._indicators:
            result = indicator.calculate(prices, **kwargs)
            signal = indicator.has_signal(result)
            if signal:
                signals.append({"indicator": indicator.name, "signal": signal, "data": result})
        return signals


def create_default_registry() -> IndicatorRegistry:
    """기본 지표 세트가 등록된 레지스트리 생성"""
    registry = IndicatorRegistry()
    registry.register(RsiIndicator())
    registry.register(MacdIndicator())
    registry.register(MovingAverageIndicator())
    registry.register(BollingerBandIndicator())
    return registry


def create_registry_from_config(indicator_config: dict) -> IndicatorRegistry:
    """JSON 설정 딕셔너리로부터 레지스트리 생성.

    빈 설정이면 기본 레지스트리 반환.
    enabled: False 항목은 건너뜀.
    나머지 파라미터는 생성자 kwargs로 전달.
    """
    if not indicator_config:
        return create_default_registry()

    registry = IndicatorRegistry()
    for name, params in indicator_config.items():
        indicator_cls = INDICATOR_CLASSES.get(name)
        if indicator_cls is None:
            continue

        params = dict(params)
        enabled = params.pop("enabled", True)
        if not enabled:
            continue

        try:
            indicator = indicator_cls(**params)
        except TypeError:
            indicator = indicator_cls()

        registry.register(indicator)

    return registry
