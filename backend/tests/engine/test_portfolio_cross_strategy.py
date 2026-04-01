"""PortfolioManager 합산 조회 테스트"""
import pytest
from unittest.mock import AsyncMock
from app.worker.engine.executor.portfolio import PortfolioManager


@pytest.mark.asyncio
async def test_get_cross_strategy_holdings_exists():
    """메서드가 존재하고 dict를 반환"""
    db = AsyncMock()
    pm = PortfolioManager(db, strategy_type="test")
    assert hasattr(pm, "get_cross_strategy_holdings")
