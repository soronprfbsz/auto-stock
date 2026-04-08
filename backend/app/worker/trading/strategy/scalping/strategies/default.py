"""기본 전략: 기술지표 1차 필터 → AI 2차 판단"""

import structlog

from app.worker.trading.ai_advisor.base import AiAdvisorBase
from app.worker.trading.strategy.scalping.indicators.registry import IndicatorRegistry
from app.worker.trading.strategy.scalping.strategies.base import Signal, StrategyBase

logger = structlog.get_logger()

# 신호 발생 최소 지표 수 (2개 이상 일치 시 AI에 요청)
MIN_SIGNAL_COUNT = 2
# AI 신뢰도 최소 임계값 (이하면 신호 무시)
MIN_CONFIDENCE = 0.5


class DefaultStrategy(StrategyBase):
    """규칙 기반 + LLM 보조 기본 전략"""

    def __init__(self, registry: IndicatorRegistry, ai_advisor: AiAdvisorBase) -> None:
        self._registry = registry
        self._ai = ai_advisor

    async def evaluate(self, stock_code: str, tick_data: dict, price_history: list[float]) -> Signal | None:
        if len(price_history) < 60:
            return None  # 데이터 부족

        # 1차: 기술지표 분석
        signals = self._registry.detect_signals(price_history)
        indicator_values = self._registry.calculate_all(price_history)

        if len(signals) < MIN_SIGNAL_COUNT:
            return None  # 신호 부족

        # 방향 집계
        buy_count = sum(1 for s in signals if s["signal"] == "buy")
        sell_count = sum(1 for s in signals if s["signal"] == "sell")

        if buy_count == sell_count:
            return None  # 방향 불일치

        primary_direction = "buy" if buy_count > sell_count else "sell"
        logger.info(
            "기술지표 신호 감지",
            stock_code=stock_code,
            direction=primary_direction,
            signals=len(signals),
            strategy="scalping",
        )

        # 2차: AI 판단 (safe_advise: 장애 시 hold 반환)
        ai_result = await self._ai.safe_advise(
            stock_code=stock_code,
            indicators=indicator_values,
            recent_trades=tick_data.get("recent_trades"),
        )

        if ai_result.decision == "hold":
            logger.info("AI 판단: 관망", stock_code=stock_code, reasoning=ai_result.reasoning, strategy="scalping")
            return Signal(
                stock_code=stock_code,
                action="skip",
                reason="AI 관망",
                indicators=indicator_values,
                confidence=ai_result.confidence,
                signal_names=[s["indicator"] for s in signals],
                ai_decision=ai_result.decision,
                ai_reasoning=ai_result.reasoning,
                evaluation_stage="ai_block",
            )

        if ai_result.confidence < MIN_CONFIDENCE:
            logger.info(
                "AI 신뢰도 낮음, 패스",
                stock_code=stock_code,
                confidence=ai_result.confidence,
                strategy="scalping",
            )
            return Signal(
                stock_code=stock_code,
                action="skip",
                reason="AI 신뢰도 낮음",
                indicators=indicator_values,
                confidence=ai_result.confidence,
                signal_names=[s["indicator"] for s in signals],
                ai_decision=ai_result.decision,
                ai_reasoning=ai_result.reasoning,
                evaluation_stage="ai_block",
            )

        if ai_result.decision != primary_direction:
            logger.info(
                "AI 판단이 지표와 불일치, 패스",
                stock_code=stock_code,
                indicator_direction=primary_direction,
                ai_decision=ai_result.decision,
                strategy="scalping",
            )
            return Signal(
                stock_code=stock_code,
                action="skip",
                reason="AI와 지표 불일치",
                indicators=indicator_values,
                confidence=ai_result.confidence,
                signal_names=[s["indicator"] for s in signals],
                ai_decision=ai_result.decision,
                ai_reasoning=ai_result.reasoning,
                evaluation_stage="ai_block",
            )

        return Signal(
            stock_code=stock_code,
            action=ai_result.decision,
            reason=ai_result.reasoning,
            indicators=indicator_values,
            confidence=ai_result.confidence,
            signal_names=[s["indicator"] for s in signals],
            ai_decision=ai_result.decision,
            ai_reasoning=ai_result.reasoning,
            evaluation_stage="ai_pass",
        )
