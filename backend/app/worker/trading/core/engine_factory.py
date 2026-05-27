"""전략 엔진 라우팅 + 인스턴스 생성 팩토리.

multi_engine.py에서 ENGINE_REGISTRY, _load_engine_class를 옮겨왔다.
multi_engine.py에서 re-export되므로 외부 import 경로는 호환된다.
"""

from __future__ import annotations

import importlib

import structlog

logger = structlog.get_logger()

ENGINE_REGISTRY: dict[str, tuple[str, str]] = {
    "swing": ("app.worker.trading.strategy.swing.engine", "SwingEngine"),
    "swing_rsi_momentum": ("app.worker.trading.strategy.swing.engine", "SwingEngine"),
    "swing_ma20_pullback": ("app.worker.trading.strategy.swing.engine", "SwingEngine"),
    "closing_price": ("app.worker.trading.strategy.closing_price.engine", "ClosingPriceEngine"),
    "breakout": ("app.worker.trading.strategy.closing_price.engine", "ClosingPriceEngine"),
    "pullback": ("app.worker.trading.strategy.pullback.engine", "PullbackEngine"),
    "scalping": ("app.worker.trading.strategy.scalping.engine", "TradingEngine"),
    "scalping_morning": ("app.worker.trading.strategy.scalping.engine", "TradingEngine"),
    "daytrading": ("app.worker.trading.strategy.daytrading.engine", "DayTradingEngine"),
    "default": ("app.worker.trading.strategy.scalping.engine", "TradingEngine"),
}

TICK_BASED_STRATEGIES = {"scalping", "scalping_morning", "daytrading", "default"}


def _load_engine_class(strategy_type: str):
    entry = ENGINE_REGISTRY.get(strategy_type)
    if not entry:
        logger.warning("미등록 전략, 기본 엔진 사용", strategy_type=strategy_type)
        entry = ENGINE_REGISTRY["swing"]
    module_path, class_name = entry
    module = importlib.import_module(module_path)
    return getattr(module, class_name)


def create_engine(
    strategy_type: str,
    db,
    redis_client,
    strategy_config: dict,
    order_gateway,
    capital_manager,
):
    """전략 타입으로 엔진 인스턴스를 생성한다."""
    engine_cls = _load_engine_class(strategy_type)
    engine = engine_cls(
        db,
        redis_client,
        strategy_config=strategy_config,
        order_gateway=order_gateway,
    )
    engine._capital_manager = capital_manager
    return engine
