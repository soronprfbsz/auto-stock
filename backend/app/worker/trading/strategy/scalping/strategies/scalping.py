"""스캘핑 전략: 지표 기반 진입 신호 검출

AI 판단·품질 필터는 엔진(engine.py)에서 순서대로 적용:
  신호 검출(detect) → 품질 필터 → AI 최종 게이트 → 매수
"""

import structlog

from app.worker.trading.ai_advisor.base import AiAdvisorBase
from app.worker.trading.strategy.scalping.indicators.registry import IndicatorRegistry
from app.worker.trading.strategy.scalping.strategies.base import Signal, StrategyBase
from app.worker.trading.strategy.scalping.tier_classifier import SignalTierClassifier

logger = structlog.get_logger()


class ScalpingStrategy(StrategyBase):
    """지표 기반 스캘핑 전략

    진입 판단: 신호 조합의 신뢰도 기반 Tier 분류 (max/base/min)
    AI 역할: 엔진에서 품질 필터 통과 후 최종 게이트로 호출
    """

    def __init__(
        self,
        registry: IndicatorRegistry,
        ai_advisor: AiAdvisorBase,
        params: dict | None = None,
    ) -> None:
        self._registry = registry
        cfg = params or {}
        self._min_signal_count: int = cfg.get("min_signal_count", 2)
        self._min_buy_signal_count: int = cfg.get("min_buy_signal_count", self._min_signal_count)
        self._max_opposing_signals: int = cfg.get("max_opposing_signals", 1)
        self._min_data_length: int = cfg.get("min_data_length", 5)

    async def detect(self, stock_code: str, tick_data: dict, price_history: list[float]) -> Signal | None:
        """1차 기술지표 검출 (AI 호출 없음)"""
        if len(price_history) < self._min_data_length:
            return None

        kwargs = {}
        for key in ("volumes", "highs", "lows", "intraday_vwap"):
            val = tick_data.get(key)
            if val is not None:
                kwargs[key] = val

        signals = self._registry.detect_signals(price_history, **kwargs)
        indicator_values = self._registry.calculate_all(price_history, **kwargs)

        if len(signals) < self._min_signal_count:
            return None

        buy_count = sum(1 for s in signals if s["signal"] == "buy")
        sell_count = sum(1 for s in signals if s["signal"] == "sell")

        if buy_count <= sell_count:
            return None

        primary_direction = "buy"
        signal_strength = buy_count
        if buy_count < self._min_buy_signal_count:
            return None
        if sell_count > self._max_opposing_signals:
            logger.info(
                "상충 신호 과다로 스캘핑 진입 제외",
                stock_code=stock_code,
                buy_count=buy_count,
                sell_count=sell_count,
                strategy="scalping",
            )
            return None

        signal_names = [s["indicator"] for s in signals]
        tier, tier_reason = SignalTierClassifier.classify(signal_names)

        logger.info(
            "스캘핑 신호 감지",
            stock_code=stock_code,
            direction=primary_direction,
            strength=signal_strength,
            tier=tier,
            tier_reason=tier_reason,
            signals=signal_names,
            strategy="scalping",
        )

        return Signal(
            stock_code=stock_code,
            action=primary_direction,
            reason=f"Tier {tier.upper()}: {tier_reason} ({', '.join(signal_names)})",
            indicators=indicator_values,
            confidence=signal_strength / len(self._registry._indicators),
            signal_names=signal_names,
            evaluation_stage="signal",
            signal_tier=tier,
        )
