"""widen strategy_type to 32 on trade and holding

trade/holding.strategy_type가 varchar(16)으로 남아 있어 긴 전략명
(swing_ma20_pullback=19, swing_rsi_momentum=18)이 INSERT 시
StringDataRightTruncationError(value too long for varchar(16))로 실패했다.
모델은 이미 String(32)이고 다른 테이블(scan_log/scan_detail/ai_decision)도 32이므로
일치시킨다. Postgres에서 varchar 길이 확장은 메타데이터 변경이라 테이블 재작성 없이
즉시 적용된다.

Revision ID: v4n5o6p7q8r9
Revises: u3m4n5o6p7q8
Create Date: 2026-05-28 11:05:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "v4n5o6p7q8r9"
down_revision: Union[str, None] = "u3m4n5o6p7q8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column(
        "trade",
        "strategy_type",
        existing_type=sa.String(16),
        type_=sa.String(32),
        existing_nullable=True,
    )
    op.alter_column(
        "holding",
        "strategy_type",
        existing_type=sa.String(16),
        type_=sa.String(32),
        existing_nullable=False,
        existing_server_default=sa.text("'swing'::character varying"),
    )


def downgrade() -> None:
    op.alter_column(
        "holding",
        "strategy_type",
        existing_type=sa.String(32),
        type_=sa.String(16),
        existing_nullable=False,
        existing_server_default=sa.text("'swing'::character varying"),
    )
    op.alter_column(
        "trade",
        "strategy_type",
        existing_type=sa.String(32),
        type_=sa.String(16),
        existing_nullable=True,
    )
