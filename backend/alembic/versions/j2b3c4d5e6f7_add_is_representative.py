"""add is_representative to disclosure

Revision ID: j2b3c4d5e6f7
Revises: i1a2b3c4d5e6
Create Date: 2026-04-13 12:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "j2b3c4d5e6f7"
down_revision: Union[str, None] = "i1a2b3c4d5e6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "disclosure",
        sa.Column(
            "is_representative",
            sa.Boolean(),
            nullable=False,
            server_default="false",
        ),
    )
    op.create_index(
        "ix_disclosure_is_representative",
        "disclosure",
        ["is_representative"],
    )


def downgrade() -> None:
    op.drop_index("ix_disclosure_is_representative", table_name="disclosure")
    op.drop_column("disclosure", "is_representative")
