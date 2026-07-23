from app.domains.fundamental.models import (
    Dividend,
    FinancialStatement,
    FundamentalRatio,
    FundamentalUniverse,
    PriceMonthly,
)


def test_table_names_singular():
    assert FinancialStatement.__tablename__ == "financial_statement"
    assert FundamentalRatio.__tablename__ == "fundamental_ratio"
    assert Dividend.__tablename__ == "dividend"
    assert PriceMonthly.__tablename__ == "price_monthly"
    assert FundamentalUniverse.__tablename__ == "fundamental_universe"


def test_financial_statement_unique_constraint():
    uniques = [c for c in FinancialStatement.__table__.constraints if c.__class__.__name__ == "UniqueConstraint"]
    cols = {tuple(c.columns.keys()) for c in uniques}
    assert ("stock_code", "bsns_year", "reprt_code", "fs_div", "sj_div", "account_id") in cols


def test_fundamental_ratio_is_report_level():
    uniques = [c for c in FundamentalRatio.__table__.constraints if c.__class__.__name__ == "UniqueConstraint"]
    cols = {tuple(c.columns.keys()) for c in uniques}
    assert ("stock_code", "bsns_year", "reprt_code") in cols


def test_no_trading_mode_column():
    for model in (FinancialStatement, FundamentalRatio, Dividend, PriceMonthly, FundamentalUniverse):
        assert "trading_mode" not in model.__table__.columns
