"""create scan_log table

Revision ID: b4c5d6e7f8a9
Revises: a3b4c5d6e7f8
Create Date: 2026-04-03 17:00:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b4c5d6e7f8a9"
down_revision: Union[str, None] = "a3b4c5d6e7f8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "scan_log",
        sa.Column("id", sa.dialects.postgresql.UUID(as_uuid=False), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("strategy_config_id", sa.dialects.postgresql.UUID(as_uuid=False), sa.ForeignKey("strategy_config.id"), nullable=True),
        sa.Column("strategy_type", sa.String(32), nullable=False),
        sa.Column("scanned_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("total_checked", sa.Integer(), server_default="0", nullable=False),
        sa.Column("candidates_found", sa.Integer(), server_default="0", nullable=False),
        sa.Column("candidates_passed", sa.Integer(), server_default="0", nullable=False),
        sa.Column("status", sa.String(16), server_default="success", nullable=False),
        sa.Column("message", sa.Text(), server_default="", nullable=False),
        comment="전략별 스크리닝 실행 이력",
    )
    op.create_index("idx_scan_log_strategy_type", "scan_log", ["strategy_type"])
    op.create_index("idx_scan_log_scanned_at", "scan_log", ["scanned_at"])
    op.create_index("idx_scan_log_strategy_config_id", "scan_log", ["strategy_config_id"])


def downgrade() -> None:
    op.drop_table("scan_log")
