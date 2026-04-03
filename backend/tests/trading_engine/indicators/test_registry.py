"""지표 레지스트리 테스트"""

from app.worker.trading.strategy.scalping.indicators.registry import (
    create_default_registry,
    create_registry_from_config,
)


def test_create_default_registry_has_4_indicators():
    registry = create_default_registry()
    assert len(registry._indicators) == 4


def test_create_registry_from_config_creates_correct_indicators():
    config = {
        "rsi": {"period": 9},
        "macd": {"fast": 5, "slow": 13, "signal": 8},
        "vwap": {"enabled": True},
        "volume_ratio": {"threshold": 3.0, "ma_period": 20},
        "atr": {"period": 14},
    }
    registry = create_registry_from_config(config)
    assert len(registry._indicators) == 5
    names = [ind.name for ind in registry._indicators]
    assert "rsi" in names
    assert "vwap" in names
    assert "atr" in names


def test_create_registry_from_config_skips_disabled():
    config = {
        "rsi": {"period": 14},
        "vwap": {"enabled": False},
    }
    registry = create_registry_from_config(config)
    names = [ind.name for ind in registry._indicators]
    assert "rsi" in names
    assert "vwap" not in names


def test_create_registry_from_empty_config_uses_defaults():
    registry = create_registry_from_config({})
    assert len(registry._indicators) == 4


def test_calculate_all_passes_kwargs():
    registry = create_registry_from_config({"vwap": {}})
    prices = [100.0, 98.0, 102.0, 97.0, 95.0]
    volumes = [1000, 800, 1200, 900, 1100]
    result = registry.calculate_all(prices, volumes=volumes)
    assert "vwap" in result
    assert result["vwap"]["vwap"] is not None


def test_create_registry_from_config_unknown_indicator_is_skipped():
    config = {
        "rsi": {},
        "unknown_indicator": {"foo": "bar"},
    }
    registry = create_registry_from_config(config)
    names = [ind.name for ind in registry._indicators]
    assert "rsi" in names
    assert len(registry._indicators) == 1


def test_create_registry_from_config_invalid_params_fallback_to_defaults():
    config = {
        "rsi": {"nonexistent_param": 999},
    }
    registry = create_registry_from_config(config)
    assert len(registry._indicators) == 1
    assert registry._indicators[0].name == "rsi"


def test_detect_signals_passes_kwargs():
    registry = create_registry_from_config({"vwap": {"deviation_threshold": 0.0}})
    prices = [100.0] * 10
    volumes = [1000] * 10
    signals = registry.detect_signals(prices, volumes=volumes)
    # deviation_threshold=0.0이면 deviation==0이므로 신호 없음
    assert isinstance(signals, list)
