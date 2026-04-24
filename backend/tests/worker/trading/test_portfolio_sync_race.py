"""PortfolioManager.update_after_buy의 HoldingSync 레이스 가드 테스트.

171120 케이스 재현: HoldingSync가 KIS 잔고를 읽어 Holding(qty=306)을 생성한 직후
update_after_buy가 호출되면 sync가 이미 반영한 수량에 또 +306을 더해 qty=612가
되는 버그를 방지한다.
"""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.worker.trading.executor.portfolio import PortfolioManager


def _make_holding(quantity: int, updated_at: datetime, stock_code: str = "005930"):
    return SimpleNamespace(
        stock_code=stock_code,
        stock_name="삼성전자",
        strategy_type="scalping",
        trading_mode="mock",
        quantity=quantity,
        average_buy_price=70000,
        updated_at=updated_at,
    )


def _db_returning(holding):
    db = AsyncMock()
    result = MagicMock()
    result.scalar_one_or_none = MagicMock(return_value=holding)
    db.execute = AsyncMock(return_value=result)
    db.add = MagicMock()
    db.commit = AsyncMock()
    return db


@pytest.mark.asyncio
async def test_skip_when_sync_just_created_matching_holding():
    """sync가 방금 생성한 holding(qty가 매수 수량과 동일)이면 중복 증분 skip."""
    now = datetime.now(timezone.utc)
    holding = _make_holding(quantity=306, updated_at=now - timedelta(seconds=3))
    db = _db_returning(holding)
    pm = PortfolioManager(db, strategy_type="scalping", trading_mode="mock")

    await pm.update_after_buy("005930", "삼성전자", quantity=306, price=70000)

    # quantity는 그대로 306이어야 함 (612로 증분되지 않음)
    assert holding.quantity == 306


@pytest.mark.asyncio
async def test_accumulate_when_holding_is_old():
    """holding이 오래된 것(1분+)이면 정상적으로 수량을 누적 (pyramid 케이스)."""
    now = datetime.now(timezone.utc)
    holding = _make_holding(quantity=100, updated_at=now - timedelta(seconds=120))
    db = _db_returning(holding)
    pm = PortfolioManager(db, strategy_type="scalping", trading_mode="mock")

    await pm.update_after_buy("005930", "삼성전자", quantity=50, price=71000)

    assert holding.quantity == 150  # 100 + 50


@pytest.mark.asyncio
async def test_accumulate_when_quantity_differs():
    """수량이 다르면 pyramid로 간주하고 정상 누적."""
    now = datetime.now(timezone.utc)
    # 최근 업데이트지만 수량이 매수분과 다름 → sync 반영이 아니라 별개 매수
    holding = _make_holding(quantity=100, updated_at=now - timedelta(seconds=5))
    db = _db_returning(holding)
    pm = PortfolioManager(db, strategy_type="scalping", trading_mode="mock")

    await pm.update_after_buy("005930", "삼성전자", quantity=50, price=71000)

    assert holding.quantity == 150


@pytest.mark.asyncio
async def test_create_new_when_no_existing_holding():
    """holding 없으면 신규 생성 — race guard는 영향 없음."""
    db = _db_returning(None)
    pm = PortfolioManager(db, strategy_type="scalping", trading_mode="mock")

    await pm.update_after_buy("005930", "삼성전자", quantity=306, price=70000)

    # db.add가 호출되어 신규 Holding이 등록되어야 함
    db.add.assert_called_once()


@pytest.mark.asyncio
async def test_naive_datetime_updated_at_handled():
    """updated_at이 naive datetime(UTC 가정)이어도 예외 없이 처리."""
    now = datetime.now(timezone.utc).replace(tzinfo=None)  # naive
    holding = _make_holding(quantity=306, updated_at=now)
    db = _db_returning(holding)
    pm = PortfolioManager(db, strategy_type="scalping", trading_mode="mock")

    await pm.update_after_buy("005930", "삼성전자", quantity=306, price=70000)

    assert holding.quantity == 306  # skip됨


@pytest.mark.asyncio
async def test_stock_name_filled_even_when_skipped():
    """skip되더라도 stock_name이 비어있으면 채워준다."""
    now = datetime.now(timezone.utc)
    holding = _make_holding(quantity=306, updated_at=now - timedelta(seconds=3))
    holding.stock_name = ""  # sync가 이름 채우지 못한 경우
    db = _db_returning(holding)
    pm = PortfolioManager(db, strategy_type="scalping", trading_mode="mock")

    await pm.update_after_buy("005930", "삼성전자", quantity=306, price=70000)

    assert holding.stock_name == "삼성전자"


@pytest.mark.asyncio
async def test_skip_when_updated_at_is_none_and_quantity_matches():
    """updated_at이 None이어도 수량이 정확히 일치하면 race로 간주해 skip.

    027050(코리아나) 케이스 가드: HoldingSync가 방금 INSERT한 Holding의 server_default
    `func.now()`가 세션 identity-map/expire 타이밍으로 Python 객체에 None 상태일 때,
    quantity 완전 일치를 "막 생성된 sync 결과"의 signature로 받아들여 이중집계 방지.
    피라미드 매수는 통상 quantity가 다르거나 holding이 오래된 상태라 영향 없음.
    """
    holding = _make_holding(quantity=273, updated_at=None)
    db = _db_returning(holding)
    pm = PortfolioManager(db, strategy_type="scalping", trading_mode="mock")

    await pm.update_after_buy("027050", "코리아나", quantity=273, price=2289)

    assert holding.quantity == 273  # 546으로 이중집계되지 않음


@pytest.mark.asyncio
async def test_accumulate_when_updated_at_none_but_quantity_differs():
    """updated_at이 None이라도 수량이 다르면 pyramid로 간주하고 정상 누적.

    방어 완화가 너무 공격적이어서 합법적 pyramid를 막지 않도록 확인.
    """
    holding = _make_holding(quantity=100, updated_at=None)
    db = _db_returning(holding)
    pm = PortfolioManager(db, strategy_type="scalping", trading_mode="mock")

    await pm.update_after_buy("005930", "삼성전자", quantity=50, price=71000)

    assert holding.quantity == 150  # 100 + 50
