"""재무·주식총수·배당 백필 워커 테스트."""

import pytest
from sqlalchemy import select

from app.domains.fundamental.models import Dividend, FundamentalRatio
from app.domains.fundamental.repositories import FundamentalRepository
from app.external.dart.fundamentals import FinStmtLine
from app.worker.fundamental.financials_backfill import (
    _default_rcept_dt,
    backfill_one,
    backfill_universe,
)


def test_default_rcept_dt_conservative_disclosure_lag():
    assert _default_rcept_dt("2023", "11011") == "20240401"  # 사업보고서: 다음해 4/1
    assert _default_rcept_dt("2023", "11012") == "20230815"  # 반기
    assert _default_rcept_dt("2023", "11013") == "20230515"  # 1분기
    assert _default_rcept_dt("2023", "11014") == "20231115"  # 3분기


class _FakeDart:
    """정상 응답 fake. sj_div/account_id 중복 없이 단일 세트."""

    async def fetch_statement_lines(self, corp_code, bsns_year, reprt_code):
        return (
            [
                FinStmtLine(account_id="a", account_nm="당기순이익", sj_div="IS", thstrm_amount=80),
                FinStmtLine(account_id="b", account_nm="자본총계", sj_div="BS", thstrm_amount=800),
            ],
            "CFS",
        )

    async def fetch_shares_outstanding(self, corp_code, bsns_year, reprt_code):
        return 10

    async def fetch_dividend(self, corp_code, bsns_year, reprt_code):
        return {"dps": 500, "total_dividend": 5000, "payout_ratio": 30.0}


@pytest.mark.asyncio
async def test_backfill_one_persists_statement_and_ratio(db_session):
    ok = await backfill_one(_FakeDart(), db_session, "005930", "C1", "2023", "11011")
    assert ok is True

    repo = FundamentalRepository(db_session)
    ratio = await repo.get_latest_ratio_asof("005930", "20240401")
    assert ratio is not None
    assert round(ratio.roe, 4) == 0.1  # 80/800
    assert ratio.shares_outstanding == 10


@pytest.mark.asyncio
async def test_backfill_one_returns_false_when_no_lines(db_session):
    class _EmptyDart(_FakeDart):
        async def fetch_statement_lines(self, corp_code, bsns_year, reprt_code):
            return [], ""

    ok = await backfill_one(_EmptyDart(), db_session, "005930", "C1", "2023", "11011")
    assert ok is False


@pytest.mark.asyncio
async def test_backfill_one_dedupes_duplicate_lines_from_dart(db_session):
    """DART 응답이 (sj_div, account_id) 중복 라인을 반환해도 unique 제약 위반 없이 처리된다."""

    class _DupDart(_FakeDart):
        async def fetch_statement_lines(self, corp_code, bsns_year, reprt_code):
            return (
                [
                    FinStmtLine(account_id="a", account_nm="당기순이익", sj_div="IS", thstrm_amount=80),
                    FinStmtLine(account_id="a", account_nm="당기순이익", sj_div="IS", thstrm_amount=80),
                    FinStmtLine(account_id="b", account_nm="자본총계", sj_div="BS", thstrm_amount=800),
                ],
                "CFS",
            )

    ok = await backfill_one(_DupDart(), db_session, "005930", "C1", "2023", "11011")
    assert ok is True

    repo = FundamentalRepository(db_session)
    ratio = await repo.get_latest_ratio_asof("005930", "20240401")
    assert ratio is not None
    assert round(ratio.roe, 4) == 0.1


@pytest.mark.asyncio
async def test_backfill_one_persists_dividend_only_for_annual_report(db_session):
    ok = await backfill_one(_FakeDart(), db_session, "005930", "C1", "2023", "11011")
    assert ok is True

    div = (await db_session.execute(select(Dividend).where(Dividend.stock_code == "005930"))).scalar_one_or_none()
    assert div is not None
    assert div.dps == 500
    assert div.rcept_dt == "20240401"


@pytest.mark.asyncio
async def test_backfill_one_skips_dividend_fetch_for_non_annual_report(db_session):
    class _DividendCalledDart(_FakeDart):
        async def fetch_dividend(self, corp_code, bsns_year, reprt_code):
            raise AssertionError("11011 이 아닌 보고서에서 배당 조회가 호출되면 안 된다")

    ok = await backfill_one(_DividendCalledDart(), db_session, "005930", "C1", "2023", "11013")
    assert ok is True

    div = (await db_session.execute(select(Dividend).where(Dividend.stock_code == "005930"))).scalar_one_or_none()
    assert div is None


@pytest.mark.asyncio
async def test_backfill_universe_isolates_failures_and_persists_successes(db_session):
    """한 종목이 매 호출마다 실패해도(rollback) 다른 종목의 백필은 정상 커밋된다."""

    class _MixedDart(_FakeDart):
        async def fetch_statement_lines(self, corp_code, bsns_year, reprt_code):
            if corp_code == "FAIL":
                raise RuntimeError("DART 장애 시뮬레이션")
            return await super().fetch_statement_lines(corp_code, bsns_year, reprt_code)

    universe = [
        {"stock_code": "999999", "corp_code": "FAIL"},
        {"stock_code": "005930", "corp_code": "C1"},
    ]
    await backfill_universe(_MixedDart(), db_session, universe, ["2023"], throttle_sec=0)

    failed = (
        (await db_session.execute(select(FundamentalRatio).where(FundamentalRatio.stock_code == "999999")))
        .scalars()
        .all()
    )
    assert failed == []

    ok_rows = (
        (await db_session.execute(select(FundamentalRatio).where(FundamentalRatio.stock_code == "005930")))
        .scalars()
        .all()
    )
    assert len(ok_rows) == 4  # REPRT_CODES 4종 전부 커밋됨
