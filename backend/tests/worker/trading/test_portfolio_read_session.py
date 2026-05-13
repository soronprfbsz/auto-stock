"""PortfolioManager read-only 메서드가 트랜잭션을 명시적으로 닫는지 검증.

배경: AsyncSession은 autobegin=True 라 첫 SELECT가 트랜잭션을 시작한다. 장기 보유
세션에서 read-only SELECT 후 commit/rollback이 없으면 idle-in-transaction이 누적되어
DDL 마이그레이션의 AccessExclusiveLock 획득을 무한 지연시킨다. (2026-05-13 사고)
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.worker.trading.executor.portfolio import PortfolioManager


def _db_with_execute(result_value, *, scalar=False, scalars_iter=None):
    db = AsyncMock()
    result = MagicMock()
    if scalar:
        result.scalar = MagicMock(return_value=result_value)
    elif scalars_iter is not None:
        scalars = MagicMock()
        scalars.all = MagicMock(return_value=scalars_iter)
        result.scalars = MagicMock(return_value=scalars)
    else:
        result.scalar_one_or_none = MagicMock(return_value=result_value)
    db.execute = AsyncMock(return_value=result)
    db.commit = AsyncMock()
    return db


@pytest.mark.asyncio
async def test_get_holding_commits_to_close_readonly_transaction():
    db = _db_with_execute(None)
    pm = PortfolioManager(db, strategy_type="scalping", trading_mode="mock")
    await pm.get_holding("005930")
    db.commit.assert_called_once()


@pytest.mark.asyncio
async def test_get_holdings_commits_to_close_readonly_transaction():
    db = _db_with_execute(None, scalars_iter=[])
    pm = PortfolioManager(db, strategy_type="scalping", trading_mode="mock")
    await pm.get_holdings()
    db.commit.assert_called_once()


@pytest.mark.asyncio
async def test_get_holdings_count_commits_to_close_readonly_transaction():
    db = _db_with_execute(0, scalar=True)
    pm = PortfolioManager(db, strategy_type="scalping", trading_mode="mock")
    count = await pm.get_holdings_count()
    assert count == 0
    db.commit.assert_called_once()


@pytest.mark.asyncio
async def test_get_cross_strategy_holdings_commits_to_close_readonly_transaction():
    holding = SimpleNamespace(stock_code="005930", quantity=10, average_buy_price=70000)
    db = _db_with_execute(None, scalars_iter=[holding])
    pm = PortfolioManager(db, strategy_type="scalping", trading_mode="mock")
    totals = await pm.get_cross_strategy_holdings()
    assert totals == {"005930": 700000}
    db.commit.assert_called_once()
