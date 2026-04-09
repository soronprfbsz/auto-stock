"""add pipeline_id to scan_detail

Revision ID: g1a2b3c4d5e6
Revises: f8a9b0c1d2e3
Create Date: 2026-04-09
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

revision = "g1a2b3c4d5e6"
down_revision = "f8a9b0c1d2e3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "scan_detail",
        sa.Column("pipeline_id", UUID(as_uuid=False), nullable=True),
    )
    op.create_index("idx_scan_detail_pipeline_id", "scan_detail", ["pipeline_id"])
    op.execute(
        "COMMENT ON COLUMN scan_detail.pipeline_id IS '파이프라인 그룹 식별자 (같은 종목의 candidate~terminal을 묶음)'"
    )


def downgrade() -> None:
    op.drop_index("idx_scan_detail_pipeline_id", table_name="scan_detail")
    op.drop_column("scan_detail", "pipeline_id")
