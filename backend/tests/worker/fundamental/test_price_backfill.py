"""월봉 가격 백필 워커 테스트."""

import pytest
from sqlalchemy import select

from app.domains.fundamental.models import PriceMonthly
from app.domains.fundamental.repositories import FundamentalRepository
from app.external.kis.models import DailyPrice
from app.worker.fundamental.price_backfill import backfill_prices


class _FakeKis:
    async def get_monthly_prices(self, code, start, end):
        return [
            DailyPrice(date="20240131", close_price=70000),
            DailyPrice(date="20240229", close_price=72000),
        ]


@pytest.mark.asyncio
async def test_backfill_prices_persists_monthly(db_session):
    n = await backfill_prices(_FakeKis(), db_session, [{"stock_code": "005930"}], "20240101", "20240301")
    assert n == 2

    rows = (await db_session.execute(select(PriceMonthly).where(PriceMonthly.stock_code == "005930"))).scalars().all()
    assert {r.ym for r in rows} == {"202401", "202402"}


@pytest.mark.asyncio
async def test_backfill_prices_isolates_failures_and_persists_successes(db_session):
    """한 종목의 get_monthly_prices 가 실패해도(rollback) 다른 종목의 백필은 정상 커밋된다."""

    class _MixedKis(_FakeKis):
        async def get_monthly_prices(self, code, start, end):
            if code == "FAIL":
                raise RuntimeError("KIS 장애 시뮬레이션")
            return await super().get_monthly_prices(code, start, end)

    universe = [{"stock_code": "FAIL"}, {"stock_code": "005930"}]
    n = await backfill_prices(_MixedKis(), db_session, universe, "20240101", "20240301")
    assert n == 2

    failed_rows = (
        (await db_session.execute(select(PriceMonthly).where(PriceMonthly.stock_code == "FAIL"))).scalars().all()
    )
    assert failed_rows == []

    ok_rows = (
        (await db_session.execute(select(PriceMonthly).where(PriceMonthly.stock_code == "005930"))).scalars().all()
    )
    assert len(ok_rows) == 2


@pytest.mark.asyncio
async def test_backfill_prices_rolls_back_after_flush_failure(db_session, monkeypatch):
    """flush 이후(행 add 후) 실패해도 rollback 으로 세션이 정상화되어 다음 종목이 커밋된다.

    rollback 이 없으면 000001 의 flush 된 부분쓰기가 세션에 남아 다음 종목의 commit 에
    묻어가 커밋된다(부분 데이터 누출). 실패 지점은 upsert_monthly_prices 안에서
    "행을 flush 한 뒤 예외"로 직접 만든다 — 같은 달 중복 봉은 이제 정상 처리되므로
    더 이상 IntegrityError 를 유발하지 않는다.
    """
    original = FundamentalRepository.upsert_monthly_prices

    async def _flush_then_fail(self, stock_code, bars):
        if stock_code == "000001":
            self.db.add(PriceMonthly(stock_code=stock_code, ym="202401", trade_date="20240131", close=1000))
            await self.db.flush()
            raise RuntimeError("flush 이후 실패 시뮬레이션")
        return await original(self, stock_code, bars)

    monkeypatch.setattr(FundamentalRepository, "upsert_monthly_prices", _flush_then_fail)

    universe = [{"stock_code": "000001"}, {"stock_code": "000002"}]
    await backfill_prices(_FakeKis(), db_session, universe, "20240101", "20240301")

    ok_rows = (
        (await db_session.execute(select(PriceMonthly).where(PriceMonthly.stock_code == "000002"))).scalars().all()
    )
    assert len(ok_rows) == 2

    failed_rows = (
        (await db_session.execute(select(PriceMonthly).where(PriceMonthly.stock_code == "000001"))).scalars().all()
    )
    assert failed_rows == []


@pytest.mark.asyncio
async def test_backfill_prices_keeps_history_when_pagination_repeats_boundary_month(db_session):
    """페이지 경계에서 같은 달 봉이 두 번 오더라도 그 종목의 이력 전체를 잃지 않는다."""

    class _BoundaryDupKis:
        async def get_monthly_prices(self, code, start, end):
            return [
                DailyPrice(date="20240131", close_price=1000),
                DailyPrice(date="20240115", close_price=1100),  # 2페이지에 겹쳐 온 같은 달 봉
                DailyPrice(date="20240229", close_price=1200),
            ]

    n = await backfill_prices(_BoundaryDupKis(), db_session, [{"stock_code": "000003"}], "20240101", "20240301")
    assert n == 2

    rows = (await db_session.execute(select(PriceMonthly).where(PriceMonthly.stock_code == "000003"))).scalars().all()
    assert {r.ym for r in rows} == {"202401", "202402"}
    assert next(r for r in rows if r.ym == "202401").close == 1000
