"""지표 등록/일괄 계산 관리 (OCP: 새 지표 추가 시 등록만 하면 됨)"""

from app.trading_engine.indicators.base import IndicatorBase
from app.trading_engine.indicators.bollinger import BollingerBandIndicator
from app.trading_engine.indicators.macd import MacdIndicator
from app.trading_engine.indicators.moving_average import MovingAverageIndicator
from app.trading_engine.indicators.rsi import RsiIndicator


class IndicatorRegistry:
    """기술적 지표 레지스트리"""

    def __init__(self) -> None:
        self._indicators: list[IndicatorBase] = []

    def register(self, indicator: IndicatorBase) -> None:
        self._indicators.append(indicator)

    def calculate_all(self, prices: list[float]) -> dict:
        """등록된 모든 지표를 일괄 계산"""
        results: dict = {}
        for indicator in self._indicators:
            results[indicator.name] = indicator.calculate(prices)
        return results

    def detect_signals(self, prices: list[float]) -> list[dict]:
        """모든 지표에서 매매 신호 탐지"""
        signals: list[dict] = []
        for indicator in self._indicators:
            result = indicator.calculate(prices)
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
