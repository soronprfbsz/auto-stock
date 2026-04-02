"""add strategy_type to ai_decision

Revision ID: e1f2a3b4c5d6
Revises: d0e1f2a3b4c5
Create Date: 2026-04-02 17:40:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e1f2a3b4c5d6"
down_revision: Union[str, None] = "d0e1f2a3b4c5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("ai_decision", sa.Column("strategy_type", sa.String(32), nullable=True))
    # 기존 데이터: Trade 테이블에서 strategy_type 역참조
    op.execute("""
        UPDATE ai_decision ad
        SET strategy_type = t.strategy_type
        FROM trade t
        WHERE t.ai_decision_id = ad.id::text
          AND t.strategy_type IS NOT NULL
    """)


def downgrade() -> None:
    op.drop_column("ai_decision", "strategy_type")
