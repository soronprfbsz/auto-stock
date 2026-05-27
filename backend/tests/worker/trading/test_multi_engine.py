"""MultiStrategyEngine 통합 테스트"""

from app.worker.trading.core.multi_engine import (
    ENGINE_REGISTRY,
    TICK_BASED_STRATEGIES,
    _load_engine_class,
)


def test_engine_registry_has_all_types():
    assert "swing" in ENGINE_REGISTRY
    assert "swing_rsi_momentum" in ENGINE_REGISTRY
    assert "daytrading" in ENGINE_REGISTRY
    assert "scalping_vwap" in ENGINE_REGISTRY
    assert "default" in ENGINE_REGISTRY
    assert "swing_momentum" not in ENGINE_REGISTRY
    # 구 scalping·scalping_morning 제거됨 (scalping_vwap로 대체).
    assert "scalping" not in ENGINE_REGISTRY
    assert "scalping_morning" not in ENGINE_REGISTRY


def test_scalping_vwap_uses_tick_engine():
    module_path, class_name = ENGINE_REGISTRY["scalping_vwap"]
    assert class_name == "ScalpingVwapEngine"
    assert module_path == "app.worker.trading.strategy.scalping_vwap.engine"


def test_swing_rsi_momentum_uses_swing_engine():
    """swing_rsi_momentum은 SwingEngine 클래스를 사용"""
    module_path, class_name = ENGINE_REGISTRY["swing_rsi_momentum"]
    assert class_name == "SwingEngine"
    assert module_path == "app.worker.trading.strategy.swing.engine"


def test_daytrading_uses_daytrading_engine():
    module_path, class_name = ENGINE_REGISTRY["daytrading"]
    assert class_name == "DayTradingEngine"
    assert module_path == "app.worker.trading.strategy.daytrading.engine"


def test_tick_based_strategies():
    assert "scalping_vwap" in TICK_BASED_STRATEGIES
    assert "daytrading" in TICK_BASED_STRATEGIES
    assert "default" in TICK_BASED_STRATEGIES
    assert "swing" not in TICK_BASED_STRATEGIES
    assert "swing_rsi_momentum" not in TICK_BASED_STRATEGIES
    # 구 scalping 제거됨.
    assert "scalping" not in TICK_BASED_STRATEGIES


def test_load_engine_class_swing():
    cls = _load_engine_class("swing")
    assert cls.__name__ == "SwingEngine"


def test_load_engine_class_daytrading():
    cls = _load_engine_class("daytrading")
    assert cls.__name__ == "DayTradingEngine"


def test_load_engine_class_scalping_vwap():
    cls = _load_engine_class("scalping_vwap")
    assert cls.__name__ == "ScalpingVwapEngine"
    assert cls.DEFAULT_STRATEGY_TYPE == "scalping_vwap"


def test_load_engine_class_unknown_fallback():
    cls = _load_engine_class("nonexistent")
    assert cls.__name__ == "SwingEngine"
