"""fix holding unique constraint to include trading_mode

Revision ID: a5b6c7d8e9f0
Revises: f4a5b6c7d8e9
Create Date: 2026-04-06
"""
from alembic import op

revision = "a5b6c7d8e9f0"
down_revision = "f4a5b6c7d8e9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("uq_holding_stock_code_strategy", "holding", type_="unique")
    op.create_unique_constraint("uq_holding_stock_strategy_mode", "holding", ["stock_code", "strategy_type", "trading_mode"])

    op.drop_constraint("disclosure_rcept_no_key", "disclosure", type_="unique")
    op.create_unique_constraint("uq_disclosure_rcept_no_mode", "disclosure", ["rcept_no", "trading_mode"])


def downgrade() -> None:
    op.drop_constraint("uq_holding_stock_strategy_mode", "holding", type_="unique")
    op.create_unique_constraint("uq_holding_stock_code_strategy", "holding", ["stock_code", "strategy_type"])

    op.drop_constraint("uq_disclosure_rcept_no_mode", "disclosure", type_="unique")
    op.create_unique_constraint("disclosure_rcept_no_key", "disclosure", ["rcept_no"])
