"""스캘핑 전략 테스트"""

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.worker.trading.ai_advisor.base import AiDecisionResult
from app.worker.trading.strategy.scalping.indicators.registry import create_registry_from_config
from app.worker.trading.strategy.scalping.strategies.scalping import ScalpingStrategy


@pytest.fixture
def ai_advisor():
    advisor = MagicMock()
    advisor.safe_advise = AsyncMock(return_value=AiDecisionResult(decision="buy", confidence=0.8, reasoning="test"))
    return advisor


@pytest.fixture
def strategy(ai_advisor):
    registry = create_registry_from_config({"rsi": {"period": 9}, "volume_ratio": {"threshold": 3.0, "ma_period": 5}})
    return ScalpingStrategy(
        registry=registry,
        ai_advisor=ai_advisor,
        params={"min_signal_count": 1, "min_data_length": 5},
    )


@pytest.mark.asyncio
async def test_returns_none_when_insufficient_data(strategy):
    signal = await strategy.evaluate("005930", {}, [100.0] * 4)
    assert signal is None


@pytest.mark.asyncio
async def test_returns_none_when_no_signals(strategy):
    signal = await strategy.evaluate("005930", {}, [50.0] * 30)
    # RSI with constant prices = 50 → no signal
    assert signal is None


@pytest.mark.asyncio
async def test_requires_stronger_buy_consensus(ai_advisor):
    registry = MagicMock()
    registry.detect_signals.return_value = [
        {"indicator": "rsi", "signal": "buy"},
        {"indicator": "macd", "signal": "buy"},
        {"indicator": "bollinger", "signal": "sell"},
    ]
    registry.calculate_all.return_value = {"rsi": {"rsi": 20}}
    registry._indicators = [object(), object(), object(), object()]
    strategy = ScalpingStrategy(
        registry=registry,
        ai_advisor=ai_advisor,
        params={"min_signal_count": 3, "min_buy_signal_count": 3, "max_opposing_signals": 0, "min_data_length": 5},
    )

    signal = await strategy.evaluate("005930", {}, [100.0] * 20)

    assert signal is None


@pytest.mark.asyncio
async def test_returns_buy_when_buy_consensus_is_strong(ai_advisor):
    registry = MagicMock()
    registry.detect_signals.return_value = [
        {"indicator": "rsi", "signal": "buy"},
        {"indicator": "macd", "signal": "buy"},
        {"indicator": "volume_ratio", "signal": "buy"},
    ]
    registry.calculate_all.return_value = {"rsi": {"rsi": 20}}
    registry._indicators = [object(), object(), object()]
    strategy = ScalpingStrategy(
        registry=registry,
        ai_advisor=ai_advisor,
        params={"min_signal_count": 3, "min_buy_signal_count": 3, "max_opposing_signals": 0, "min_data_length": 5},
    )

    signal = await strategy.evaluate("005930", {}, [100.0] * 20)

    assert signal is not None
    assert signal.action == "buy"


@pytest.mark.asyncio
async def test_returns_ai_block_signal_when_ai_strongly_opposes():
    advisor = MagicMock()
    advisor.safe_advise = AsyncMock(return_value=AiDecisionResult(decision="sell", confidence=0.9, reasoning="하락 위험"))
    registry = MagicMock()
    registry.detect_signals.return_value = [
        {"indicator": "rsi", "signal": "buy"},
        {"indicator": "macd", "signal": "buy"},
    ]
    registry.calculate_all.return_value = {"rsi": {"rsi": 20}}
    registry._indicators = [object(), object(), object()]
    strategy = ScalpingStrategy(
        registry=registry,
        ai_advisor=advisor,
        params={"min_signal_count": 2, "min_buy_signal_count": 2, "max_opposing_signals": 1, "min_data_length": 5},
    )

    signal = await strategy.evaluate("005930", {}, [100.0] * 20)

    assert signal is not None
    assert signal.action == "skip"
    assert signal.evaluation_stage == "ai_block"
    assert signal.ai_decision == "sell"
    assert signal.ai_reasoning == "하락 위험"
