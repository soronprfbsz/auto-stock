"""add fundamental data layer tables

Revision ID: 84b9e94e9ae2
Revises: a9s0t1u2v3w4
Create Date: 2026-07-23 11:01:12.650975
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "84b9e94e9ae2"
down_revision: Union[str, None] = "a9s0t1u2v3w4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "dividend",
        sa.Column("id", sa.UUID(as_uuid=False), nullable=False),
        sa.Column("stock_code", sa.String(length=16), nullable=False),
        sa.Column("bsns_year", sa.String(length=4), nullable=False),
        sa.Column("dps", sa.BigInteger(), nullable=True),
        sa.Column("total_dividend", sa.BigInteger(), nullable=True),
        sa.Column("payout_ratio", sa.Float(), nullable=True),
        sa.Column("rcept_dt", sa.String(length=8), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("stock_code", "bsns_year", name="uq_dividend_year"),
    )
    op.create_index(op.f("ix_dividend_stock_code"), "dividend", ["stock_code"], unique=False)
    op.create_table(
        "financial_statement",
        sa.Column("id", sa.UUID(as_uuid=False), nullable=False),
        sa.Column("stock_code", sa.String(length=16), nullable=False),
        sa.Column("corp_code", sa.String(length=8), nullable=False),
        sa.Column("bsns_year", sa.String(length=4), nullable=False),
        sa.Column("reprt_code", sa.String(length=5), nullable=False),
        sa.Column("fs_div", sa.String(length=3), nullable=False),
        sa.Column("sj_div", sa.String(length=3), nullable=False),
        sa.Column("account_id", sa.String(length=100), nullable=False),
        sa.Column("account_nm", sa.String(length=200), nullable=False),
        sa.Column("thstrm_amount", sa.BigInteger(), nullable=True),
        sa.Column("rcept_no", sa.String(length=40), nullable=False),
        sa.Column("rcept_dt", sa.String(length=8), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "stock_code", "bsns_year", "reprt_code", "fs_div", "sj_div", "account_id", name="uq_fin_stmt_line"
        ),
    )
    op.create_index(op.f("ix_financial_statement_corp_code"), "financial_statement", ["corp_code"], unique=False)
    op.create_index(op.f("ix_financial_statement_rcept_dt"), "financial_statement", ["rcept_dt"], unique=False)
    op.create_index(op.f("ix_financial_statement_stock_code"), "financial_statement", ["stock_code"], unique=False)
    op.create_table(
        "fundamental_ratio",
        sa.Column("id", sa.UUID(as_uuid=False), nullable=False),
        sa.Column("stock_code", sa.String(length=16), nullable=False),
        sa.Column("bsns_year", sa.String(length=4), nullable=False),
        sa.Column("reprt_code", sa.String(length=5), nullable=False),
        sa.Column("fs_div", sa.String(length=3), nullable=False),
        sa.Column("revenue", sa.BigInteger(), nullable=True),
        sa.Column("operating_income", sa.BigInteger(), nullable=True),
        sa.Column("net_income", sa.BigInteger(), nullable=True),
        sa.Column("total_equity", sa.BigInteger(), nullable=True),
        sa.Column("total_liabilities", sa.BigInteger(), nullable=True),
        sa.Column("operating_cash_flow", sa.BigInteger(), nullable=True),
        sa.Column("shares_outstanding", sa.BigInteger(), nullable=True),
        sa.Column("eps", sa.Float(), nullable=True),
        sa.Column("bps", sa.Float(), nullable=True),
        sa.Column("roe", sa.Float(), nullable=True),
        sa.Column("debt_ratio", sa.Float(), nullable=True),
        sa.Column("operating_margin", sa.Float(), nullable=True),
        sa.Column("net_margin", sa.Float(), nullable=True),
        sa.Column("rcept_dt", sa.String(length=8), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("stock_code", "bsns_year", "reprt_code", name="uq_fund_ratio_report"),
    )
    op.create_index(op.f("ix_fundamental_ratio_rcept_dt"), "fundamental_ratio", ["rcept_dt"], unique=False)
    op.create_index(op.f("ix_fundamental_ratio_stock_code"), "fundamental_ratio", ["stock_code"], unique=False)
    op.create_table(
        "fundamental_universe",
        sa.Column("id", sa.UUID(as_uuid=False), nullable=False),
        sa.Column("stock_code", sa.String(length=16), nullable=False),
        sa.Column("corp_code", sa.String(length=8), nullable=True),
        sa.Column("market", sa.String(length=8), nullable=True),
        sa.Column("name", sa.String(length=100), nullable=True),
        sa.Column("market_cap_oku", sa.BigInteger(), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("stock_code", name="uq_fund_universe_stock"),
    )
    op.create_index(op.f("ix_fundamental_universe_stock_code"), "fundamental_universe", ["stock_code"], unique=False)
    op.create_table(
        "price_monthly",
        sa.Column("id", sa.UUID(as_uuid=False), nullable=False),
        sa.Column("stock_code", sa.String(length=16), nullable=False),
        sa.Column("ym", sa.String(length=6), nullable=False),
        sa.Column("trade_date", sa.String(length=8), nullable=True),
        sa.Column("close", sa.BigInteger(), nullable=False),
        sa.Column("open", sa.BigInteger(), nullable=True),
        sa.Column("high", sa.BigInteger(), nullable=True),
        sa.Column("low", sa.BigInteger(), nullable=True),
        sa.Column("volume", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("stock_code", "ym", name="uq_price_monthly"),
    )
    op.create_index(op.f("ix_price_monthly_stock_code"), "price_monthly", ["stock_code"], unique=False)
    op.create_index(op.f("ix_price_monthly_trade_date"), "price_monthly", ["trade_date"], unique=False)
    op.create_index(op.f("ix_price_monthly_ym"), "price_monthly", ["ym"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_price_monthly_ym"), table_name="price_monthly")
    op.drop_index(op.f("ix_price_monthly_trade_date"), table_name="price_monthly")
    op.drop_index(op.f("ix_price_monthly_stock_code"), table_name="price_monthly")
    op.drop_table("price_monthly")
    op.drop_index(op.f("ix_fundamental_universe_stock_code"), table_name="fundamental_universe")
    op.drop_table("fundamental_universe")
    op.drop_index(op.f("ix_fundamental_ratio_stock_code"), table_name="fundamental_ratio")
    op.drop_index(op.f("ix_fundamental_ratio_rcept_dt"), table_name="fundamental_ratio")
    op.drop_table("fundamental_ratio")
    op.drop_index(op.f("ix_financial_statement_stock_code"), table_name="financial_statement")
    op.drop_index(op.f("ix_financial_statement_rcept_dt"), table_name="financial_statement")
    op.drop_index(op.f("ix_financial_statement_corp_code"), table_name="financial_statement")
    op.drop_table("financial_statement")
    op.drop_index(op.f("ix_dividend_stock_code"), table_name="dividend")
    op.drop_table("dividend")
