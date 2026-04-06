"""widen disclosure rcept_no to varchar(40)

Revision ID: e3f4a5b6c7d8
Revises: d2e3f4a5b6c7
Create Date: 2026-04-06
"""

import sqlalchemy as sa
from alembic import op

revision = "e3f4a5b6c7d8"
down_revision = "d2e3f4a5b6c7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("disclosure", "rcept_no", type_=sa.String(40), existing_type=sa.String(20))


def downgrade() -> None:
    op.alter_column("disclosure", "rcept_no", type_=sa.String(20), existing_type=sa.String(40))
