"""add strategy_config table

Revision ID: a1b2c3d4e5f6
Revises: 063c2efcd51e
Create Date: 2026-03-29 00:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "a1b2c3d4e5f6"
down_revision: Union[str, None] = "063c2efcd51e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "strategy_config",
        sa.Column("id", sa.UUID(as_uuid=False), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("display_name", sa.String(length=128), nullable=False),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column("config", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_strategy_config")),
        sa.UniqueConstraint("name", name=op.f("uq_strategy_config_name")),
        comment="전략/스크리너/리스크 설정 (JSON 기반 유연한 파라미터)",
    )
    op.create_index(op.f("idx_strategy_config_category"), "strategy_config", ["category"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("idx_strategy_config_category"), table_name="strategy_config")
    op.drop_table("strategy_config")
