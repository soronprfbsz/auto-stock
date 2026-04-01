"""remove swing_momentum_strategy config

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-04-01 14:00:00.000000
"""
from typing import Sequence, Union

from alembic import op

revision: str = "f6a7b8c9d0e1"
down_revision: Union[str, None] = "e5f6a7b8c9d0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("DELETE FROM strategy_config WHERE name = 'swing_momentum_strategy'")


def downgrade() -> None:
    pass  # 복구 불필요 — 재삽입은 seeds.py 또는 수동으로 처리
