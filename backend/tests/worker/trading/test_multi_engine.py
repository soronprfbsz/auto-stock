"""MultiStrategyEngine 통합 테스트"""


from app.worker.trading.core.multi_engine import (
    ENGINE_REGISTRY,
    TICK_BASED_STRATEGIES,
    _load_engine_class,
)


def test_engine_registry_has_all_types():
    assert "swing" in ENGINE_REGISTRY
    assert "swing_rsi_momentum" in ENGINE_REGISTRY
    assert "scalping" in ENGINE_REGISTRY
    assert "default" in ENGINE_REGISTRY
    assert "swing_momentum" not in ENGINE_REGISTRY


def test_swing_rsi_momentum_uses_swing_engine():
    """swing_rsi_momentum은 SwingEngine 클래스를 사용"""
    module_path, class_name = ENGINE_REGISTRY["swing_rsi_momentum"]
    assert class_name == "SwingEngine"
    assert module_path == "app.worker.trading.strategy.swing.engine"


def test_scalping_uses_trading_engine():
    module_path, class_name = ENGINE_REGISTRY["scalping"]
    assert class_name == "TradingEngine"


def test_tick_based_strategies():
    assert "scalping" in TICK_BASED_STRATEGIES
    assert "default" in TICK_BASED_STRATEGIES
    assert "swing" not in TICK_BASED_STRATEGIES
    assert "swing_rsi_momentum" not in TICK_BASED_STRATEGIES


def test_load_engine_class_swing():
    cls = _load_engine_class("swing")
    assert cls.__name__ == "SwingEngine"


def test_load_engine_class_scalping():
    cls = _load_engine_class("scalping")
    assert cls.__name__ == "TradingEngine"


def test_load_engine_class_unknown_fallback():
    cls = _load_engine_class("nonexistent")
    assert cls.__name__ == "SwingEngine"
