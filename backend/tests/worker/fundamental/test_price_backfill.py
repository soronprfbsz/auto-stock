"""월봉 가격 백필 워커 테스트."""

import pytest
from sqlalchemy import select

from app.domains.fundamental.models import PriceMonthly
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
