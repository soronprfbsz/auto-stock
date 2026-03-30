"""add disclosure table

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-03-30 17:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "b2c3d4e5f6a7"
down_revision: Union[str, None] = "a1b2c3d4e5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "disclosure",
        sa.Column("id", postgresql.UUID(as_uuid=False), nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("rcept_no", sa.String(20), nullable=False),
        sa.Column("stock_code", sa.String(16), nullable=False),
        sa.Column("corp_name", sa.String(100), nullable=False),
        sa.Column("report_nm", sa.String(500), nullable=False),
        sa.Column("rcept_dt", sa.String(8), nullable=False),
        sa.Column("corp_cls", sa.String(1), nullable=False),
        sa.Column("ai_score", sa.Float(), nullable=True),
        sa.Column("ai_sentiment", sa.String(16), nullable=True),
        sa.Column("ai_reasoning", sa.Text(), nullable=True),
        sa.Column("is_actionable", sa.Boolean(), nullable=True, server_default=sa.text("false")),
        sa.Column("event_type", sa.String(20), nullable=True),
        sa.Column("risk_flags", sa.Text(), nullable=True),
        sa.Column("exclude_reason", sa.String(100), nullable=True),
        sa.Column("entry_score", sa.Float(), nullable=True),
        sa.Column("entered_price", sa.Integer(), nullable=True),
        sa.Column("entered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("exit_due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("rcept_no"),
    )
    op.create_index("idx_disclosure_stock_code", "disclosure", ["stock_code"])
    op.create_index("idx_disclosure_rcept_dt", "disclosure", ["rcept_dt"])


def downgrade() -> None:
    op.drop_index("idx_disclosure_rcept_dt")
    op.drop_index("idx_disclosure_stock_code")
    op.drop_table("disclosure")
