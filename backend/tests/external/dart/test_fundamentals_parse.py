import io
import zipfile

from app.external.dart.fundamentals import (
    FundamentalFigures,
    _to_int,
    compute_ratios,
    extract_figures,
    parse_corp_code_zip,
    parse_dividend,
    parse_shares_outstanding,
    parse_statement_lines,
)


def _acnt_all_payload():
    return {
        "status": "000",
        "list": [
            {"account_id": "ifrs-full_Revenue", "account_nm": "매출액", "sj_div": "IS", "thstrm_amount": "1,000,000"},
            {
                "account_id": "dart_OperatingIncomeLoss",
                "account_nm": "영업이익",
                "sj_div": "IS",
                "thstrm_amount": "120,000",
            },
            {
                "account_id": "ifrs-full_ProfitLoss",
                "account_nm": "당기순이익",
                "sj_div": "IS",
                "thstrm_amount": "80,000",
            },
            {"account_id": "ifrs-full_Equity", "account_nm": "자본총계", "sj_div": "BS", "thstrm_amount": "800,000"},
            {
                "account_id": "ifrs-full_Liabilities",
                "account_nm": "부채총계",
                "sj_div": "BS",
                "thstrm_amount": "400,000",
            },
            {"account_id": "x", "account_nm": "영업활동현금흐름", "sj_div": "CF", "thstrm_amount": "90,000"},
        ],
    }


def test_parse_statement_lines_strips_commas():
    lines = parse_statement_lines(_acnt_all_payload())
    assert len(lines) == 6
    rev = next(line for line in lines if line.account_nm == "매출액")
    assert rev.thstrm_amount == 1_000_000


def test_parse_statement_lines_bad_status_returns_empty():
    assert parse_statement_lines({"status": "013", "message": "no data"}) == []


def test_extract_figures_maps_canonical_accounts():
    fig = extract_figures(parse_statement_lines(_acnt_all_payload()))
    assert fig.revenue == 1_000_000
    assert fig.operating_income == 120_000
    assert fig.net_income == 80_000
    assert fig.total_equity == 800_000
    assert fig.total_liabilities == 400_000
    assert fig.operating_cash_flow == 90_000


def test_compute_ratios():
    fig = FundamentalFigures(
        revenue=1_000_000,
        operating_income=120_000,
        net_income=80_000,
        total_equity=800_000,
        total_liabilities=400_000,
        operating_cash_flow=90_000,
    )
    r = compute_ratios(fig, shares=10_000)
    assert round(r["roe"], 4) == 0.1  # 80000/800000
    assert round(r["debt_ratio"], 4) == 0.5  # 400000/800000
    assert round(r["operating_margin"], 4) == 0.12
    assert round(r["net_margin"], 4) == 0.08
    assert r["eps"] == 8.0  # 80000/10000
    assert r["bps"] == 80.0  # 800000/10000


def test_compute_ratios_handles_zero_and_none():
    fig = FundamentalFigures(
        revenue=0,
        operating_income=None,
        net_income=80_000,
        total_equity=0,
        total_liabilities=100,
        operating_cash_flow=None,
    )
    r = compute_ratios(fig, shares=None)
    assert r["roe"] is None  # equity=0 → None (0 division 방지)
    assert r["operating_margin"] is None  # op_income None
    assert r["net_margin"] is None  # revenue 0
    assert r["eps"] is None  # shares None


def test_parse_shares_outstanding_common_stock():
    payload = {
        "status": "000",
        "list": [
            {"se": "보통주", "istc_totqy": "1,000,000"},
            {"se": "우선주", "istc_totqy": "50,000"},
        ],
    }
    assert parse_shares_outstanding(payload) == 1_000_000


def test_parse_dividend():
    payload = {
        "status": "000",
        "list": [
            {"se": "주당 현금배당금(원)", "thstrm": "500"},
            {"se": "현금배당금총액(백만원)", "thstrm": "5,000"},
            {"se": "현금배당성향(%)", "thstrm": "30.5"},
        ],
    }
    d = parse_dividend(payload)
    assert d["dps"] == 500
    assert d["total_dividend"] == 5_000
    assert d["payout_ratio"] == 30.5


def test_to_int_non_finite_returns_none():
    assert _to_int("inf") is None
    assert _to_int("Infinity") is None
    assert _to_int("-inf") is None
    assert _to_int("1e400") is None


def test_parse_corp_code_zip_listed_only():
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?><result>'
        "<list><corp_code>00126380</corp_code><corp_name>삼성전자</corp_name>"
        "<stock_code>005930</stock_code><modify_date>20240101</modify_date></list>"
        "<list><corp_code>00999999</corp_code><corp_name>비상장</corp_name>"
        "<stock_code> </stock_code><modify_date>20240101</modify_date></list>"
        "</result>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("CORPCODE.xml", xml.encode("utf-8"))
    mapping = parse_corp_code_zip(buf.getvalue())
    assert mapping == {"005930": "00126380"}
