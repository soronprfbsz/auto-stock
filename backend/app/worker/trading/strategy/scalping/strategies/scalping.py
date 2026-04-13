"""스캘핑 전략: 지표 기반 진입 + AI 예외 차단 필터"""

import structlog

from app.worker.trading.ai_advisor.base import AiAdvisorBase
from app.worker.trading.constants import AI_BLOCK_MIN_CONFIDENCE
from app.worker.trading.strategy.scalping.indicators.registry import IndicatorRegistry
from app.worker.trading.strategy.scalping.strategies.base import Signal, StrategyBase
from app.worker.trading.strategy.scalping.tier_classifier import SignalTierClassifier

logger = structlog.get_logger()


class ScalpingStrategy(StrategyBase):
    """지표 기반 스캘핑 전략

    진입 판단: 신호 조합의 신뢰도 기반 Tier 분류 (max/base/min)
    AI 역할: 예외 차단 필터 (명확히 위험한 상황만 거부)
    """

    def __init__(
        self,
        registry: IndicatorRegistry,
        ai_advisor: AiAdvisorBase,
        params: dict | None = None,
    ) -> None:
        self._registry = registry
        self._ai = ai_advisor
        cfg = params or {}
        self._min_signal_count: int = cfg.get("min_signal_count", 2)
        self._min_buy_signal_count: int = cfg.get("min_buy_signal_count", self._min_signal_count)
        self._max_opposing_signals: int = cfg.get("max_opposing_signals", 1)
        self._min_data_length: int = cfg.get("min_data_length", 5)
        self._skip_ai: bool = cfg.get("skip_ai", False)

    async def evaluate(self, stock_code: str, tick_data: dict, price_history: list[float]) -> Signal | None:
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

        primary_direction = "buy" if buy_count > sell_count else "sell"
        signal_strength = max(buy_count, sell_count)
        if primary_direction != "buy":
            return None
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

        # AI 예외 차단 필터: 명확히 위험한 상황만 거부 (skip_ai=True면 생략)
        ai_decision = "skipped" if self._skip_ai else None
        ai_reasoning = "AI 평가 생략" if self._skip_ai else None
        if not self._skip_ai:
            ai_result = await self._ai.safe_advise(
                stock_code=stock_code,
                indicators=indicator_values,
                recent_trades=tick_data.get("recent_trades"),
            )
            ai_decision = ai_result.decision
            ai_reasoning = ai_result.reasoning

            # AI가 반대 방향을 높은 확신으로 제시 → 차단
            if ai_result.decision != "hold" and ai_result.decision != primary_direction:
                if ai_result.confidence >= AI_BLOCK_MIN_CONFIDENCE:
                    logger.info(
                        "AI 예외 차단",
                        stock_code=stock_code,
                        indicator=primary_direction,
                        ai=ai_result.decision,
                        confidence=ai_result.confidence,
                        reason=ai_result.reasoning,
                        strategy="scalping",
                    )
                    return Signal(
                        stock_code=stock_code,
                        action="skip",
                        reason="AI가 반대 방향 고확신 제시",
                        indicators=indicator_values,
                        confidence=ai_result.confidence,
                        signal_names=signal_names,
                        ai_decision=ai_result.decision,
                        ai_reasoning=ai_result.reasoning,
                        evaluation_stage="ai_block",
                    )
                # 확신 낮으면 지표를 따름
                logger.info(
                    "AI 불일치이지만 확신 낮아 지표 우선",
                    stock_code=stock_code,
                    ai=ai_result.decision,
                    confidence=ai_result.confidence,
                    strategy="scalping",
                )
            elif ai_result.decision == "hold":
                return Signal(
                    stock_code=stock_code,
                    action="skip",
                    reason="AI 관망",
                    indicators=indicator_values,
                    confidence=ai_result.confidence,
                    signal_names=signal_names,
                    ai_decision=ai_result.decision,
                    ai_reasoning=ai_result.reasoning,
                    evaluation_stage="ai_block",
                )

        return Signal(
            stock_code=stock_code,
            action=primary_direction,
            reason=f"Tier {tier.upper()}: {tier_reason} ({', '.join(signal_names)})",
            indicators=indicator_values,
            confidence=signal_strength / len(self._registry._indicators),
            signal_names=signal_names,
            ai_decision=ai_decision,
            ai_reasoning=ai_reasoning,
            evaluation_stage="ai_pass" if not self._skip_ai else "signal",
            signal_tier=tier,
        )
