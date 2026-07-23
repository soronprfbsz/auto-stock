import pytest

from app.domains.fundamental.repositories import FundamentalRepository
from app.external.dart.fundamentals import FinStmtLine, FundamentalFigures


@pytest.mark.asyncio
async def test_upsert_statement_lines_idempotent(db_session):
    repo = FundamentalRepository(db_session)
    lines = [FinStmtLine(account_id="ifrs-full_Equity", account_nm="자본총계", sj_div="BS", thstrm_amount=500)]
    n1 = await repo.upsert_statement_lines("005930", "00126380", "2023", "11011", "CFS", "R1", "20240315", lines)
    n2 = await repo.upsert_statement_lines("005930", "00126380", "2023", "11011", "CFS", "R1", "20240315", lines)
    assert n1 == 1
    assert n2 == 0  # 중복 삽입 없음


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
