import pytest
from sqlalchemy import select

from app.domains.fundamental.models import PriceMonthly
from app.domains.fundamental.repositories import FundamentalRepository
from app.external.dart.fundamentals import FinStmtLine, FundamentalFigures
from app.external.kis.models import DailyPrice


@pytest.mark.asyncio
async def test_upsert_statement_lines_idempotent(db_session):
    repo = FundamentalRepository(db_session)
    lines = [FinStmtLine(account_id="ifrs-full_Equity", account_nm="자본총계", sj_div="BS", thstrm_amount=500)]
    n1 = await repo.upsert_statement_lines("005930", "00126380", "2023", "11011", "CFS", "R1", "20240315", lines)
    n2 = await repo.upsert_statement_lines("005930", "00126380", "2023", "11011", "CFS", "R1", "20240315", lines)
    assert n1 == 1
    assert n2 == 0  # 중복 삽입 없음


@pytest.mark.asyncio
async def test_get_persisted_ratio_keys_returns_stored_units(db_session):
    repo = FundamentalRepository(db_session)
    ratios = {"roe": 0.1, "debt_ratio": None, "operating_margin": None, "net_margin": None, "eps": None, "bps": None}
    await repo.upsert_fundamental_ratio(
        "005930", "2023", "11011", "CFS", "20240315", FundamentalFigures(net_income=80, total_equity=800), 10, ratios
    )
    await repo.upsert_fundamental_ratio(
        "000660", "2022", "11012", "CFS", "20230815", FundamentalFigures(net_income=80, total_equity=800), 10, ratios
    )
    keys = await repo.get_persisted_ratio_keys()
    assert keys == {("005930", "2023", "11011"), ("000660", "2022", "11012")}


@pytest.mark.asyncio
async def test_get_latest_ratio_asof_respects_point_in_time(db_session):
    repo = FundamentalRepository(db_session)
    fig = FundamentalFigures(net_income=80, total_equity=800)
    await repo.upsert_fundamental_ratio(
        "005930",
        "2022",
        "11011",
        "CFS",
        "20230315",
        fig,
        10,
        {"roe": 0.1, "debt_ratio": None, "operating_margin": None, "net_margin": None, "eps": 8.0, "bps": 80.0},
    )
    await repo.upsert_fundamental_ratio(
        "005930",
        "2023",
        "11011",
        "CFS",
        "20240315",
        fig,
        10,
        {"roe": 0.1, "debt_ratio": None, "operating_margin": None, "net_margin": None, "eps": 8.0, "bps": 80.0},
    )
    # 2024-01-01 기준: 2023보고서(20240315)는 아직 미공시 → 2022보고서 선택
    r = await repo.get_latest_ratio_asof("005930", "20240101")
    assert r.bsns_year == "2022"
    # 2024-06-01 기준: 2023보고서 선택
    r2 = await repo.get_latest_ratio_asof("005930", "20240601")
    assert r2.bsns_year == "2023"


@pytest.mark.asyncio
async def test_get_latest_ratio_asof_includes_report_filed_on_asof_date(db_session):
    """asof == rcept_dt 경계: 그날 공시된 보고서는 그날부터 보인다(<= 방향 고정)."""
    repo = FundamentalRepository(db_session)
    ratios = {"roe": 0.1, "debt_ratio": None, "operating_margin": None, "net_margin": None, "eps": None, "bps": None}
    await repo.upsert_fundamental_ratio(
        "005930", "2023", "11011", "CFS", "20240315", FundamentalFigures(net_income=80, total_equity=800), 10, ratios
    )
    r = await repo.get_latest_ratio_asof("005930", "20240315")
    assert r is not None and r.bsns_year == "2023"


@pytest.mark.asyncio
async def test_upsert_monthly_prices_dedupes_same_month_within_one_call(db_session):
    """KIS 페이지네이션(cursor_end = 최소일-1)은 경계 달을 두 페이지에 걸쳐 반환할 수 있다.

    한 호출 안에 같은 (stock_code, ym) 봉이 둘 있으면 예전엔 IntegrityError 로
    그 종목의 가격 이력 전체가 날아갔다. 월말 종가(가장 늦은 date)가 이긴다.
    """
    repo = FundamentalRepository(db_session)
    bars = [
        DailyPrice(date="20240115", close_price=1100),
        DailyPrice(date="20240131", close_price=1000),
        DailyPrice(date="20240229", close_price=1200),
    ]
    n = await repo.upsert_monthly_prices("005930", bars)
    assert n == 2

    rows = (await db_session.execute(select(PriceMonthly).where(PriceMonthly.stock_code == "005930"))).scalars().all()
    assert len(rows) == 3 - 1
    jan = next(r for r in rows if r.ym == "202401")
    assert jan.close == 1000  # 월말(20240131) 종가
    assert jan.trade_date == "20240131"


@pytest.mark.asyncio
async def test_upsert_monthly_prices_records_trade_date(db_session):
    """price_monthly 는 ym 만이 아니라 실제 거래일을 보존해야 월중 룩어헤드를 막을 수 있다."""
    repo = FundamentalRepository(db_session)
    await repo.upsert_monthly_prices("005930", [DailyPrice(date="20240131", close_price=1000)])
    row = (await db_session.execute(select(PriceMonthly).where(PriceMonthly.stock_code == "005930"))).scalar_one()
    assert row.trade_date == "20240131"


@pytest.mark.asyncio
async def test_get_price_asof_respects_point_in_time(db_session):
    repo = FundamentalRepository(db_session)
    await repo.upsert_monthly_prices(
        "005930",
        [
            DailyPrice(date="20260229", close_price=1000),
            DailyPrice(date="20260331", close_price=2000),
        ],
    )
    # 3/15 리밸런스: 3/31 종가는 아직 존재하지 않는다 → 2월 봉
    r = await repo.get_price_asof("005930", "20260315")
    assert r is not None and r.ym == "202602" and r.close == 1000
    # 경계: asof == trade_date 면 그 봉을 선택
    r_eq = await repo.get_price_asof("005930", "20260331")
    assert r_eq is not None and r_eq.ym == "202603"
    # 전 구간보다 이른 기준일이면 None
    assert await repo.get_price_asof("005930", "20260101") is None


@pytest.mark.asyncio
async def test_get_price_asof_excludes_rows_without_trade_date(db_session):
    """trade_date 없는 레거시 행은 point-in-time 을 보장할 수 없으므로 제외한다."""
    db_session.add(PriceMonthly(stock_code="005930", ym="202601", close=900))
    await db_session.flush()
    repo = FundamentalRepository(db_session)
    assert await repo.get_price_asof("005930", "20261231") is None
