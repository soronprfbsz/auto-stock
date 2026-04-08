"""scan_detail에 가격 추적 컬럼 추가

Revision ID: a1b2c3d4e5f6
Revises: 0f1e2d3c4b5a
Create Date: 2026-04-08
"""

from alembic import op
import sqlalchemy as sa

revision = "a1b2c3d4e5f6"
down_revision = "0f1e2d3c4b5a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("scan_detail", sa.Column("price_at_event", sa.BigInteger(), nullable=True,
                  comment="이벤트 발생 시점 현재가"))
    op.add_column("scan_detail", sa.Column("context", sa.JSON(), nullable=True,
                  comment="진입 판단 맥락 (VWAP, 고점대비, 거래량비율 등)"))
    op.add_column("scan_detail", sa.Column("price_after_5m", sa.BigInteger(), nullable=True,
                  comment="5분 후 가격 (배치 백필)"))
    op.add_column("scan_detail", sa.Column("price_after_10m", sa.BigInteger(), nullable=True,
                  comment="10분 후 가격 (배치 백필)"))
    op.add_column("scan_detail", sa.Column("strategy_type", sa.String(32), nullable=True,
                  comment="전략 타입 (scan_log JOIN 없이 직접 조회)"))


def downgrade() -> None:
    op.drop_column("scan_detail", "strategy_type")
    op.drop_column("scan_detail", "price_after_10m")
    op.drop_column("scan_detail", "price_after_5m")
    op.drop_column("scan_detail", "context")
    op.drop_column("scan_detail", "price_at_event")
