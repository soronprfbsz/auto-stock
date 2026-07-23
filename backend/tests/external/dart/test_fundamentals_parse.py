import io
import zipfile

import pytest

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


def test_parse_statement_lines_keeps_rcept_no():
    """실제 공시일 산출의 원천이므로 rcept_no(14자리)를 버리지 않고 보존한다."""
    payload = {
        "status": "000",
        "list": [
            {
                "rcept_no": "20240312000123",
                "account_id": "ifrs-full_Equity",
                "account_nm": "자본총계",
                "sj_div": "BS",
                "thstrm_amount": "500",
            },
        ],
    }
    assert parse_statement_lines(payload)[0].rcept_no == "20240312000123"


def test_parse_statement_lines_synthesizes_key_for_non_standard_account_id():
    """DART 는 비표준계정에 '-표준계정코드 미사용-' 리터럴을 채운다.

    그대로 두면 한 보고서의 모든 비표준 계정이 같은 (sj_div, account_id) 키로 뭉개져
    _dedupe_lines 에서 하나만 남고 나머지 원천 라인이 유실된다.
    """
    payload = {
        "status": "000",
        "list": [
            {
                "account_id": "-표준계정코드 미사용-",
                "account_nm": "기타포괄손익",
                "sj_div": "IS",
                "ord": "7",
                "thstrm_amount": "100",
            },
            {
                "account_id": "-표준계정코드 미사용-",
                "account_nm": "기타영업외수익",
                "sj_div": "IS",
                "ord": "8",
                "thstrm_amount": "200",
            },
        ],
    }
    lines = parse_statement_lines(payload)
    assert [line.account_id for line in lines] == ["기타포괄손익#7", "기타영업외수익#8"]


def test_parse_statement_lines_synthesized_key_falls_back_to_index_without_ord():
    payload = {
        "status": "000",
        "list": [
            {"account_id": "", "account_nm": "계정A", "sj_div": "BS", "thstrm_amount": "1"},
            {"account_id": "-표준계정코드 미사용-", "account_nm": "계정B", "sj_div": "BS", "thstrm_amount": "2"},
        ],
    }
    assert [line.account_id for line in parse_statement_lines(payload)] == ["계정A#0", "계정B#1"]


def test_parse_statement_lines_synthesized_key_fits_account_id_column():
    """account_id 컬럼은 100자 상한인데 account_nm 은 200자까지 올 수 있다."""
    payload = {
        "status": "000",
        "list": [{"account_id": "-표준계정코드 미사용-", "account_nm": "가" * 200, "sj_div": "BS", "ord": "3"}],
    }
    account_id = parse_statement_lines(payload)[0].account_id
    assert len(account_id) <= 100
    assert account_id.endswith("#3")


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


def test_parse_dividend_ignores_preferred_stock_rows():
    """stock_knd 를 무시하면 뒤에 오는 우선주 행이 보통주 DPS 를 덮어쓴다."""
    payload = {
        "status": "000",
        "list": [
            {"stock_knd": "보통주", "se": "주당 현금배당금(원)", "thstrm": "500"},
            {"stock_knd": "우선주", "se": "주당 현금배당금(원)", "thstrm": "550"},
            {"stock_knd": "보통주", "se": "현금배당성향(%)", "thstrm": "30.5"},
            {"stock_knd": "우선주", "se": "현금배당성향(%)", "thstrm": "99.9"},
            {"se": "현금배당금총액(백만원)", "thstrm": "5,000"},  # stock_knd 없는 행은 수용
        ],
    }
    d = parse_dividend(payload)
    assert d["dps"] == 500
    assert d["payout_ratio"] == 30.5
    assert d["total_dividend"] == 5_000


@pytest.mark.parametrize("placeholder", ["", "-", "—"])
def test_parse_dividend_accepts_placeholder_stock_knd(placeholder):
    """DART 는 집계행 stock_knd 에 자리표시자 대시를 채우기도 한다.

    이를 실제(비보통주) 종류로 오인해 걸러내면 total_dividend/payout_ratio 가 통째로 유실된다
    — 미표기("")와 동일하게 "수용"으로 취급해야 한다.
    """
    payload = {
        "status": "000",
        "list": [
            {"stock_knd": placeholder, "se": "주당 현금배당금(원)", "thstrm": "500"},
            {"stock_knd": placeholder, "se": "현금배당금총액(백만원)", "thstrm": "5,000"},
            {"stock_knd": placeholder, "se": "현금배당성향(%)", "thstrm": "30.5"},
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
