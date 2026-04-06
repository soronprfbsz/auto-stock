"""create scan_detail table

Revision ID: d2e3f4a5b6c7
Revises: c1d2e3f4a5b6
Create Date: 2026-04-04
"""

import sqlalchemy as sa
from alembic import op

revision = "d2e3f4a5b6c7"
down_revision = "c1d2e3f4a5b6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "scan_detail",
        sa.Column("id", sa.dialects.postgresql.UUID(as_uuid=False), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("scan_log_id", sa.dialects.postgresql.UUID(as_uuid=False), sa.ForeignKey("scan_log.id", ondelete="CASCADE"), nullable=False),
        sa.Column("stock_code", sa.String(12), nullable=False),
        sa.Column("stock_name", sa.String(60), nullable=False, server_default=""),
        sa.Column("phase", sa.String(20), nullable=False),
        sa.Column("signals", sa.dialects.postgresql.JSONB(), nullable=True),
        sa.Column("block_reason", sa.String(100), nullable=True),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("detail", sa.Text(), server_default="", nullable=False),
        sa.Column("ai_decision_id", sa.dialects.postgresql.UUID(as_uuid=False), sa.ForeignKey("ai_decision.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        comment="스크리닝 종목별 상세 이력",
    )
    op.create_index("idx_scan_detail_scan_log_id", "scan_detail", ["scan_log_id"])
    op.create_index("idx_scan_detail_stock_code", "scan_detail", ["stock_code"])
    op.create_index("idx_scan_detail_phase", "scan_detail", ["phase"])


def downgrade() -> None:
    op.drop_table("scan_detail")
