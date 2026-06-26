"""전일 미국장 레짐 게이트 (app.common.market.regime) 단위 테스트."""

from datetime import date

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.common.database import Base
from app.common.market.regime import (
    US_REGIME_GATE_KEY,
    US_REGIME_THRESHOLD_KEY,
    prior_us_return,
    us_regime_blocks_entry,
)
from app.domains.market_index.models import MarketIndexDaily


@pytest_asyncio.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=[MarketIndexDaily.__table__]))
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


async def _seed(db, rows):
    for d, close in rows:
        db.add(
            MarketIndexDaily(
                index_code="SPX",
                trade_date=date.fromisoformat(d),
                open_price=close,
                high_price=close,
                low_price=close,
                close_price=close,
                volume=None,
                source="fred",
            )
        )
    await db.flush()


@pytest.mark.asyncio
async def test_prior_us_return_computes_close_to_close(db):
    await _seed(db, [("2026-06-22", 100.0), ("2026-06-23", 102.0)])
    # as_of=06-24 → 직전 두 종가(102,100) → +2%
    r = await prior_us_return(db, as_of=date(2026, 6, 24))
    assert r == pytest.approx(0.02)


@pytest.mark.asyncio
async def test_prior_us_return_strict_less_excludes_as_of_day(db):
    # as_of 당일(06-23) US 행은 룩어헤드라 제외 → 06-22 이전 데이터로만, 1개뿐 → None
    await _seed(db, [("2026-06-22", 100.0), ("2026-06-23", 102.0)])
    r = await prior_us_return(db, as_of=date(2026, 6, 23))
    assert r is None  # trade_date<06-23 행이 06-22 하나뿐 → 수익률 계산 불가


@pytest.mark.asyncio
async def test_prior_us_return_none_when_insufficient(db):
    r = await prior_us_return(db, as_of=date(2026, 6, 24))
    assert r is None


@pytest.mark.asyncio
async def test_gate_off_by_default(db):
    await _seed(db, [("2026-06-22", 100.0), ("2026-06-23", 95.0)])  # -5%
    blocked, ret = await us_regime_blocks_entry(db, {}, as_of=date(2026, 6, 24))
    assert blocked is False  # 키 없음 = 비활성
    assert ret is None  # 비활성 시 조회 안 함


@pytest.mark.asyncio
async def test_gate_blocks_when_enabled_and_us_down(db):
    await _seed(db, [("2026-06-22", 100.0), ("2026-06-23", 95.0)])  # -5% < 0
    cfg = {US_REGIME_GATE_KEY: True}  # threshold 기본 0.0
    blocked, ret = await us_regime_blocks_entry(db, cfg, as_of=date(2026, 6, 24))
    assert blocked is True
    assert ret == pytest.approx(-0.05)


@pytest.mark.asyncio
async def test_gate_allows_when_us_up(db):
    await _seed(db, [("2026-06-22", 100.0), ("2026-06-23", 101.0)])  # +1% >= 0
    cfg = {US_REGIME_GATE_KEY: True}
    blocked, ret = await us_regime_blocks_entry(db, cfg, as_of=date(2026, 6, 24))
    assert blocked is False
    assert ret == pytest.approx(0.01)


@pytest.mark.asyncio
async def test_gate_respects_custom_threshold(db):
    await _seed(db, [("2026-06-22", 100.0), ("2026-06-23", 99.7)])  # -0.3%
    # threshold -0.5% → -0.3% 는 그보다 위라 통과
    cfg = {US_REGIME_GATE_KEY: True, US_REGIME_THRESHOLD_KEY: -0.005}
    blocked, _ = await us_regime_blocks_entry(db, cfg, as_of=date(2026, 6, 24))
    assert blocked is False


@pytest.mark.asyncio
async def test_gate_fail_open_when_no_data(db):
    # 활성화됐지만 지수 데이터 없음 → fail-open(차단 안 함)
    cfg = {US_REGIME_GATE_KEY: True}
    blocked, ret = await us_regime_blocks_entry(db, cfg, as_of=date(2026, 6, 24))
    assert blocked is False
    assert ret is None
