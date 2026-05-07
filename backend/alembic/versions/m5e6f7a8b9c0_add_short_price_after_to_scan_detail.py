"""add price_after_1m/2m/3m to scan_detail

Revision ID: m5e6f7a8b9c0
Revises: l4d5e6f7a8b9
Create Date: 2026-05-07 00:00:00.000000

스캘핑 holding period(180~240초)에 맞춘 짧은 P&L 추적 컬럼.
기존 5m/10m 은 timeout 후 가격이라 스캘핑 분석에 부정확 — 1/2/3분 추가.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m5e6f7a8b9c0"
down_revision: Union[str, None] = "l4d5e6f7a8b9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "scan_detail",
        sa.Column("price_after_1m", sa.BigInteger(), nullable=True, comment="1분 후 가격 (배치 백필)"),
    )
    op.add_column(
        "scan_detail",
        sa.Column("price_after_2m", sa.BigInteger(), nullable=True, comment="2분 후 가격 (배치 백필)"),
    )
    op.add_column(
        "scan_detail",
        sa.Column("price_after_3m", sa.BigInteger(), nullable=True, comment="3분 후 가격 (배치 백필)"),
    )


def downgrade() -> None:
    op.drop_column("scan_detail", "price_after_3m")
    op.drop_column("scan_detail", "price_after_2m")
    op.drop_column("scan_detail", "price_after_1m")
