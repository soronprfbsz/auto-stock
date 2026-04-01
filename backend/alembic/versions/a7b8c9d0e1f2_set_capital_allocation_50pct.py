"""set capital_allocation_pct to 0.5 for swing strategies

Revision ID: a7b8c9d0e1f2
Revises: f6a7b8c9d0e1
Create Date: 2026-04-01 15:00:00.000000
"""
from typing import Sequence, Union

from alembic import op

revision: str = "a7b8c9d0e1f2"
down_revision: Union[str, None] = "f6a7b8c9d0e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE strategy_config
        SET config = jsonb_set(config, '{capital_allocation_pct}', '0.5')
        WHERE name IN ('swing_strategy', 'swing_rsi_momentum_strategy')
        """
    )


def downgrade() -> None:
    op.execute(
        """
        UPDATE strategy_config
        SET config = jsonb_set(config, '{capital_allocation_pct}', '0.4')
        WHERE name = 'swing_strategy'
        """
    )
    op.execute(
        """
        UPDATE strategy_config
        SET config = jsonb_set(config, '{capital_allocation_pct}', '0.2')
        WHERE name = 'swing_rsi_momentum_strategy'
        """
    )
