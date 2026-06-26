"""MarketIndexService 적재 — FRED(US)/KIS(KR) 디스패치 + 멱등 upsert."""

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.common.database import Base
from app.domains.market_index.models import MarketIndexDaily
from app.domains.market_index.services import MarketIndexService
from app.external.fred.client import FredBar
from app.external.kis.models import IndexDailyBar


@pytest_asyncio.fixture
async def midx_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=[MarketIndexDaily.__table__]))
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


class FakeFred:
    def __init__(self, mapping: dict[str, list[FredBar]]):
        self.mapping = mapping
        self.calls: list[tuple[str, str, str]] = []

    async def fetch_daily(self, series_id, start_date, end_date):
        self.calls.append((series_id, start_date, end_date))
        return self.mapping.get(series_id, [])


class FakeKis:
    def __init__(self, mapping: dict[str, list[IndexDailyBar]]):
        self.mapping = mapping
        self.calls: list[tuple[str, str, str]] = []

    async def get_index_daily_range(self, index_code, start_date, end_date):
        self.calls.append((index_code, start_date, end_date))
        return self.mapping.get(index_code, [])


@pytest.mark.asyncio
async def test_fred_us_ingest_maps_series_and_fills_ohlc(midx_session):
    fred = FakeFred({"SP500": [FredBar("2026-06-22", 5500.1), FredBar("2026-06-23", 5510.5)]})
    svc = MarketIndexService(midx_session, fred_client=fred)

    res = await svc.ingest(["SPX"], "20260601", "20260624")

    assert res == {"SPX": 2}
    # SPX → series SP500, YYYYMMDD → YYYY-MM-DD
    assert fred.calls == [("SP500", "2026-06-01", "2026-06-24")]
    rows = (await midx_session.execute(select(MarketIndexDaily))).scalars().all()
    assert {r.index_code for r in rows} == {"SPX"}
    r0 = next(r for r in rows if str(r.trade_date) == "2026-06-22")
    # FRED 종가만 → OHLC를 close로 채움, source=fred
    assert r0.open_price == r0.high_price == r0.low_price == r0.close_price == 5500.1
    assert r0.source == "fred"
    assert r0.volume is None


@pytest.mark.asyncio
async def test_kis_kr_ingest_uses_index_code_and_real_ohlc(midx_session):
    kis = FakeKis(
        {"0001": [IndexDailyBar(date="20260623", open=8200.0, high=8300.0, low=8100.0, close=8250.0, volume=4000)]}
    )
    svc = MarketIndexService(midx_session, kis_stock=kis)

    res = await svc.ingest(["KOSPI"], "20260601", "20260624")

    assert res == {"KOSPI": 1}
    assert kis.calls == [("0001", "20260601", "20260624")]
    row = (await midx_session.execute(select(MarketIndexDaily))).scalars().one()
    assert row.index_code == "KOSPI"
    assert (row.open_price, row.high_price, row.low_price, row.close_price) == (8200.0, 8300.0, 8100.0, 8250.0)
    assert row.volume == 4000
    assert row.source == "kis"
    assert str(row.trade_date) == "2026-06-23"


@pytest.mark.asyncio
async def test_mixed_us_kr_dispatch(midx_session):
    fred = FakeFred({"SP500": [FredBar("2026-06-23", 5510.5)]})
    kis = FakeKis({"0001": [IndexDailyBar(date="20260623", open=1.0, high=2.0, low=0.5, close=1.5, volume=10)]})
    svc = MarketIndexService(midx_session, fred_client=fred, kis_stock=kis)

    res = await svc.ingest(["SPX", "KOSPI"], "20260601", "20260624")

    assert res == {"SPX": 1, "KOSPI": 1}
    assert fred.calls and kis.calls
    rows = (await midx_session.execute(select(MarketIndexDaily))).scalars().all()
    assert {r.index_code for r in rows} == {"SPX", "KOSPI"}


@pytest.mark.asyncio
async def test_ingest_is_idempotent(midx_session):
    bars = [FredBar("2026-06-23", 5510.5)]
    fred = FakeFred({"SP500": bars})
    svc = MarketIndexService(midx_session, fred_client=fred)

    await svc.ingest(["SPX"], "20260601", "20260624")
    bars[0] = FredBar("2026-06-23", 5599.9)  # 같은 날짜 값 변경
    await svc.ingest(["SPX"], "20260601", "20260624")

    rows = (await midx_session.execute(select(MarketIndexDaily))).scalars().all()
    assert len(rows) == 1  # 중복 없음
    assert rows[0].close_price == 5599.9  # 최신 값으로 갱신


@pytest.mark.asyncio
async def test_unknown_code_skipped(midx_session):
    svc = MarketIndexService(midx_session, fred_client=FakeFred({}), kis_stock=FakeKis({}))
    res = await svc.ingest(["BOGUS"], "20260601", "20260624")
    assert res == {"BOGUS": 0}


@pytest.mark.asyncio
async def test_kr_without_kis_client_is_isolated(midx_session):
    # KIS 미주입 시 KR 코드는 실패 격리(0), 예외 전파 안 함
    svc = MarketIndexService(midx_session, fred_client=FakeFred({}))
    res = await svc.ingest(["KOSPI"], "20260601", "20260624")
    assert res == {"KOSPI": 0}
