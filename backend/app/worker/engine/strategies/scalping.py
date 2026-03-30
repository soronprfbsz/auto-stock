"""스캘핑 전략: 거래량 급증 + 모멘텀 기반 단기매매"""

import structlog

from app.worker.engine.ai_advisor.base import AiAdvisorBase
from app.worker.engine.indicators.registry import IndicatorRegistry
from app.worker.engine.strategies.base import Signal, StrategyBase

logger = structlog.get_logger()

MIN_CONFIDENCE = 0.4  # 스캘핑은 기회 포착 중심이므로 0.5→0.4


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
            return None

        buy_count = sum(1 for s in signals if s["signal"] == "buy")
        sell_count = sum(1 for s in signals if s["signal"] == "sell")

        if buy_count == sell_count:
            return None

        primary_direction = "buy" if buy_count > sell_count else "sell"
        signal_strength = max(buy_count, sell_count)

        logger.info(
            "스캘핑 신호 감지",
            stock_code=stock_code,
            direction=primary_direction,
            strength=signal_strength,
            signals=[s["indicator"] for s in signals],
        )

        ai_result = await self._ai.safe_advise(
            stock_code=stock_code,
            indicators=indicator_values,
            trading_rules=self._rules,
            recent_trades=tick_data.get("recent_trades"),
        )

        if ai_result.confidence < MIN_CONFIDENCE:
            logger.info("AI 신뢰도 낮음", stock_code=stock_code, confidence=ai_result.confidence)
            return None

        # AI가 hold → 지표 신호가 3개 이상으로 강하면 지표 방향을 따름
        if ai_result.decision == "hold":
            if signal_strength >= 3:
                logger.info(
                    "AI hold이지만 강한 지표 신호로 진입",
                    stock_code=stock_code,
                    strength=signal_strength,
                )
                return Signal(
                    stock_code=stock_code,
                    action=primary_direction,
                    reason=f"강한 지표 신호({signal_strength}개), AI hold 오버라이드",
                    indicators=indicator_values,
                    confidence=ai_result.confidence,
                )
            logger.info("AI 관망", stock_code=stock_code, reasoning=ai_result.reasoning)
            return None

        # AI가 지표와 다른 방향 → 지표 신호가 강하면(3+) 지표를 따름
        if ai_result.decision != primary_direction:
            if signal_strength >= 3:
                logger.info(
                    "AI 불일치이지만 강한 지표 신호로 진입",
                    stock_code=stock_code,
                    indicator=primary_direction,
                    ai=ai_result.decision,
                    strength=signal_strength,
                )
                return Signal(
                    stock_code=stock_code,
                    action=primary_direction,
                    reason=f"지표 우선({signal_strength}개 일치), AI {ai_result.decision}",
                    indicators=indicator_values,
                    confidence=ai_result.confidence * 0.8,
                )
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
