"""전략 레지스트리: 이름 → 전략 클래스 매핑"""

from app.worker.trading.ai_advisor.base import AiAdvisorBase
from app.worker.trading.strategy.scalping.indicators.registry import create_registry_from_config
from app.worker.trading.strategy.scalping.strategies.base import StrategyBase
from app.worker.trading.strategy.scalping.strategies.default import DefaultStrategy
from app.worker.trading.strategy.scalping.strategies.scalping import ScalpingStrategy

STRATEGY_CLASSES: dict[str, type] = {
    "default": DefaultStrategy,
    "scalping": ScalpingStrategy,
}


def create_strategy(
    strategy_type: str,
    indicator_config: dict,
    ai_advisor: AiAdvisorBase,
    strategy_params: dict,
) -> StrategyBase:
    """DB 설정 기반 전략 인스턴스 생성"""
    registry = create_registry_from_config(indicator_config)
    cls = STRATEGY_CLASSES.get(strategy_type, DefaultStrategy)
    if cls == DefaultStrategy:
        return DefaultStrategy(registry=registry, ai_advisor=ai_advisor)
    return cls(registry=registry, ai_advisor=ai_advisor, params=strategy_params)
