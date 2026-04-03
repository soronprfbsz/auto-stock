"""add strategy_config_id FK to disclosure table

Revision ID: a3b4c5d6e7f8
Revises: f2a3b4c5d6e7
Create Date: 2026-04-03 16:30:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a3b4c5d6e7f8"
down_revision: Union[str, None] = "f2a3b4c5d6e7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "disclosure",
        sa.Column("strategy_config_id", sa.dialects.postgresql.UUID(as_uuid=False), nullable=True),
    )
    op.create_foreign_key(
        "fk_disclosure_strategy_config",
        "disclosure", "strategy_config",
        ["strategy_config_id"], ["id"],
    )
    op.create_index("idx_disclosure_strategy_config_id", "disclosure", ["strategy_config_id"])

    # 기존 데이터: report_nm 태그와 strategy_config.scan_tag 매칭으로 FK 채우기
    op.execute("""
        UPDATE disclosure d
        SET strategy_config_id = sc.id
        FROM strategy_config sc
        WHERE sc.scan_tag IS NOT NULL
          AND d.report_nm LIKE sc.scan_tag || '%'
          AND d.strategy_config_id IS NULL
    """)
    # swing(공시 기반): scan_tag=NULL인 전략에 매칭 (나머지 모두)
    op.execute("""
        UPDATE disclosure d
        SET strategy_config_id = sc.id
        FROM strategy_config sc
        WHERE sc.config->>'strategy_type' = 'swing'
          AND d.strategy_config_id IS NULL
          AND d.ai_score IS NOT NULL
    """)


def downgrade() -> None:
    op.drop_constraint("fk_disclosure_strategy_config", "disclosure", type_="foreignkey")
    op.drop_index("idx_disclosure_strategy_config_id")
    op.drop_column("disclosure", "strategy_config_id")
