"""기본 전략: 기술지표 신호 검출

AI 판단·품질 필터는 엔진(engine.py)에서 순서대로 적용:
  신호 검출(detect) → 품질 필터 → AI 최종 게이트 → 매수
"""

import structlog

from app.worker.trading.ai_advisor.base import AiAdvisorBase
from app.worker.trading.strategy.scalping.indicators.registry import IndicatorRegistry
from app.worker.trading.strategy.scalping.strategies.base import Signal, StrategyBase

logger = structlog.get_logger()

# 신호 발생 최소 지표 수
MIN_SIGNAL_COUNT = 2


class DefaultStrategy(StrategyBase):
    """규칙 기반 기본 전략 (AI는 엔진에서 최종 게이트로 적용)"""

    def __init__(self, registry: IndicatorRegistry, ai_advisor: AiAdvisorBase) -> None:
        self._registry = registry

    async def detect(self, stock_code: str, tick_data: dict, price_history: list[float]) -> Signal | None:
        """1차 기술지표 검출 (AI 호출 없음)"""
        if len(price_history) < 60:
            return None

        signals = self._registry.detect_signals(price_history)
        indicator_values = self._registry.calculate_all(price_history)

        if len(signals) < MIN_SIGNAL_COUNT:
            return None

        buy_count = sum(1 for s in signals if s["signal"] == "buy")
        sell_count = sum(1 for s in signals if s["signal"] == "sell")

        if buy_count == sell_count:
            return None

        primary_direction = "buy" if buy_count > sell_count else "sell"
        signal_names = [s["indicator"] for s in signals]
        logger.info(
            "기술지표 신호 감지",
            stock_code=stock_code,
            direction=primary_direction,
            signals=len(signals),
            strategy="scalping",
        )

        return Signal(
            stock_code=stock_code,
            action=primary_direction,
            reason=f"지표 신호: {', '.join(signal_names)}",
            indicators=indicator_values,
            confidence=buy_count / (buy_count + sell_count) if (buy_count + sell_count) > 0 else 0.5,
            signal_names=signal_names,
            evaluation_stage="signal",
        )
