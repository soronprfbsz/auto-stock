"""add trading_mode column to 6 tables

Revision ID: f4a5b6c7d8e9
Revises: e3f4a5b6c7d8
Create Date: 2026-04-06
"""

import sqlalchemy as sa
from alembic import op

revision = "f4a5b6c7d8e9"
down_revision = "e3f4a5b6c7d8"
branch_labels = None
depends_on = None

TABLES = ["trade", "holding", "ai_decision", "scan_log", "scan_detail", "disclosure"]


def upgrade() -> None:
    for table in TABLES:
        op.add_column(table, sa.Column("trading_mode", sa.String(8), server_default="mock", nullable=False))
        op.create_index(f"idx_{table}_trading_mode", table, ["trading_mode"])

    # 기존 데이터를 모두 mock으로 마킹 (server_default가 처리하지만 명시적으로)
    for table in TABLES:
        op.execute(f"UPDATE {table} SET trading_mode = 'mock' WHERE trading_mode IS NULL")


def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_index(f"idx_{table}_trading_mode", table)
        op.drop_column(table, "trading_mode")
