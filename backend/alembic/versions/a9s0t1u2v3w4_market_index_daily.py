"""market_index_daily 테이블 추가 (US/KR 일별 지수 OHLC)

Revision ID: a9s0t1u2v3w4
Revises: z8r9s0t1u2v3
Create Date: 2026-06-25 10:00:00.000000

전일 미국장→익일 국장 레짐 분석·게이팅의 데이터 소스. Stooq에서 일별 OHLC 적재.
(index_code, trade_date) 유니크로 멱등 upsert. index_code: SPX/NDQ/KOSPI/KOSDAQ.
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "a9s0t1u2v3w4"
down_revision: Union[str, None] = "z8r9s0t1u2v3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "market_index_daily",
        sa.Column("id", sa.UUID(as_uuid=False), nullable=False),
        sa.Column("index_code", sa.String(length=16), nullable=False),
        sa.Column("trade_date", sa.Date(), nullable=False),
        sa.Column("open_price", sa.Float(), nullable=False),
        sa.Column("high_price", sa.Float(), nullable=False),
        sa.Column("low_price", sa.Float(), nullable=False),
        sa.Column("close_price", sa.Float(), nullable=False),
        sa.Column("volume", sa.BigInteger(), nullable=True),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("index_code", "trade_date", name="uq_market_index_daily_code_date"),
        comment="시장 지수 일별 OHLC (US/KR, 레짐 분석용)",
    )
    op.create_index(
        op.f("ix_market_index_daily_index_code"),
        "market_index_daily",
        ["index_code"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_market_index_daily_index_code"), table_name="market_index_daily")
    op.drop_table("market_index_daily")
