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
        params={"min_signal_count": 1, "min_data_length": 15},
    )


@pytest.mark.asyncio
async def test_returns_none_when_insufficient_data(strategy):
    signal = await strategy.evaluate("005930", {}, [100.0] * 10)
    assert signal is None


@pytest.mark.asyncio
async def test_returns_none_when_no_signals(strategy):
    signal = await strategy.evaluate("005930", {}, [50.0] * 30)
    # RSI with constant prices = 50 → no signal
    assert signal is None
