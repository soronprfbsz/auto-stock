"""스캘핑 전략: 거래량 급증 + 모멘텀 기반 단기매매"""

import structlog

from app.worker.engine.ai_advisor.base import AiAdvisorBase
from app.worker.engine.indicators.registry import IndicatorRegistry
from app.worker.engine.strategies.base import Signal, StrategyBase

logger = structlog.get_logger()

MIN_CONFIDENCE = 0.5


class ScalpingStrategy(StrategyBase):
    """거래량 급증 + 모멘텀 기반 스캘핑 전략"""

    def __init__(
        self,
        registry: IndicatorRegistry,
        ai_advisor: AiAdvisorBase,
        trading_rules: list[dict],
        params: dict | None = None,
    ) -> None:
        self._registry = registry
        self._ai = ai_advisor
        self._rules = trading_rules
        cfg = params or {}
        self._min_signal_count: int = cfg.get("min_signal_count", 2)
        self._min_data_length: int = cfg.get("min_data_length", 30)

    async def evaluate(self, stock_code: str, tick_data: dict, price_history: list[float]) -> Signal | None:
        if len(price_history) < self._min_data_length:
            logger.debug("데이터 부족", stock_code=stock_code, length=len(price_history), required=self._min_data_length)
            return None

        volumes = tick_data.get("volumes", [])
        highs = tick_data.get("highs", [])
        lows = tick_data.get("lows", [])

        kwargs = {}
        if volumes:
            kwargs["volumes"] = volumes
        if highs:
            kwargs["highs"] = highs
        if lows:
            kwargs["lows"] = lows

        signals = self._registry.detect_signals(price_history, **kwargs)
        indicator_values = self._registry.calculate_all(price_history, **kwargs)

        if len(signals) < self._min_signal_count:
            signal_names = [s["indicator"] for s in signals] if signals else []
            logger.debug(
                "신호 부족",
                stock_code=stock_code,
                signal_count=len(signals),
                required=self._min_signal_count,
                active_signals=signal_names,
                indicators={k: v for k, v in indicator_values.items() if v is not None},
            )
            return None

        buy_count = sum(1 for s in signals if s["signal"] == "buy")
        sell_count = sum(1 for s in signals if s["signal"] == "sell")

        if buy_count == sell_count:
            return None

        primary_direction = "buy" if buy_count > sell_count else "sell"
        logger.info(
            "스캘핑 신호 감지",
            stock_code=stock_code,
            direction=primary_direction,
            signals=[s["indicator"] for s in signals],
        )

        ai_result = await self._ai.safe_advise(
            stock_code=stock_code,
            indicators=indicator_values,
            trading_rules=self._rules,
            recent_trades=tick_data.get("recent_trades"),
        )

        if ai_result.decision == "hold":
            logger.info("AI 관망 판단", stock_code=stock_code, reasoning=ai_result.reasoning)
            return None

        if ai_result.confidence < MIN_CONFIDENCE:
            logger.info("AI 신뢰도 낮음, 패스", stock_code=stock_code, confidence=ai_result.confidence)
            return None

        if ai_result.decision != primary_direction:
            logger.info(
                "AI 판단 불일치",
                stock_code=stock_code,
                indicator=primary_direction,
                ai=ai_result.decision,
            )
            return None

        return Signal(
            stock_code=stock_code,
            action=ai_result.decision,
            reason=ai_result.reasoning,
            indicators=indicator_values,
            confidence=ai_result.confidence,
        )
