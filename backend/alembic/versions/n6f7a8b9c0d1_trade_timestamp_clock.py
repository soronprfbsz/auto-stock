"""trade.created_at/updated_at server_default to clock_timestamp

Revision ID: n6f7a8b9c0d1
Revises: m5e6f7a8b9c0
Create Date: 2026-05-13 16:00:00.000000

PostgreSQL now() = transaction_timestamp() (트랜잭션 시작 시각). idle 트랜잭션이 길어지면
created_at 이 실제 INSERT 시점보다 임의로 과거로 박혀 reconciler 의 age 기반 강등을 왜곡한다.
clock_timestamp() 는 SQL 발화 시점의 wall-clock 시각이라 트랜잭션 길이와 무관.
"""

from typing import Sequence, Union

from alembic import op
from sqlalchemy import text

revision: str = "n6f7a8b9c0d1"
down_revision: Union[str, None] = "m5e6f7a8b9c0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column("trade", "created_at", server_default=text("clock_timestamp()"))
    op.alter_column("trade", "updated_at", server_default=text("clock_timestamp()"))


def downgrade() -> None:
    op.alter_column("trade", "created_at", server_default=text("now()"))
    op.alter_column("trade", "updated_at", server_default=text("now()"))
