"""add stock metadata table

Revision ID: c9d0e1f2a3b4
Revises: b8c9d0e1f2a3
Create Date: 2026-04-02 13:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c9d0e1f2a3b4"
down_revision: Union[str, None] = "b8c9d0e1f2a3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "stock",
        sa.Column(
            "id",
            sa.dialects.postgresql.UUID(as_uuid=False),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("stock_code", sa.String(16), nullable=False, unique=True),
        sa.Column("stock_name", sa.String(64), nullable=False),
        sa.Column("market", sa.String(8), nullable=False, server_default="unknown"),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        comment="종목 메타데이터 (코드→이름 매핑)",
    )
    op.create_index("idx_stock_stock_code", "stock", ["stock_code"])

    # 기존 trade 테이블에서 올바른 종목명 데이터를 stock 테이블로 이관
    op.execute(r"""
        INSERT INTO stock (id, stock_code, stock_name)
        SELECT gen_random_uuid(), t.stock_code, t.stock_name
        FROM (
            SELECT DISTINCT stock_code, stock_name
            FROM trade
            WHERE stock_name IS NOT NULL
              AND stock_name != stock_code
              AND stock_name !~ '^\d{6}$'
        ) t
        ON CONFLICT (stock_code) DO NOTHING
    """)


def downgrade() -> None:
    op.drop_index("idx_stock_stock_code")
    op.drop_table("stock")
