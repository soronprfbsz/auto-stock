"""전략 레지스트리 테스트"""

from unittest.mock import MagicMock

from app.trading_engine.strategies.registry import STRATEGY_CLASSES, create_strategy


def test_strategy_classes_contains_default():
    assert "default" in STRATEGY_CLASSES


def test_strategy_classes_contains_scalping():
    assert "scalping" in STRATEGY_CLASSES


def test_create_strategy_default():
    strategy = create_strategy(
        strategy_type="default",
        indicator_config={},
        ai_advisor=MagicMock(),
        trading_rules=[],
        strategy_params={},
    )
    assert strategy is not None


def test_create_strategy_scalping():
    strategy = create_strategy(
        strategy_type="scalping",
        indicator_config={"rsi": {"period": 9}},
        ai_advisor=MagicMock(),
        trading_rules=[],
        strategy_params={"min_signal_count": 2},
    )
    assert strategy is not None


def test_create_strategy_unknown_falls_back_to_default():
    strategy = create_strategy(
        strategy_type="nonexistent",
        indicator_config={},
        ai_advisor=MagicMock(),
        trading_rules=[],
        strategy_params={},
    )
    from app.trading_engine.strategies.default import DefaultStrategy

    assert isinstance(strategy, DefaultStrategy)
