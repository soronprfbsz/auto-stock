"""strategy_config.id 컬럼에 server_default=gen_random_uuid() 적용

Revision ID: q9i0j1k2l3m4
Revises: p8h9i0j1k2l3
Create Date: 2026-05-26 19:00:00.000000

기존 정의(setting/models.py):
    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True,
                                    default=lambda: str(uuid4()))

→ Python-side default만 있어 ORM 경로(seeds.py 등)에서는 작동하지만
  raw SQL INSERT(마이그레이션 등)에서는 id에 NULL이 들어가 NOT NULL violation.

이 마이그레이션은 DB 측에 server_default=gen_random_uuid()를 추가해 향후 모든
INSERT(ORM·raw SQL 무관)에서 id가 자동 채워지게 한다. pgcrypto/uuid-ossp 확장
의존성은 없음(gen_random_uuid는 PG13+ 기본 내장).
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "q9i0j1k2l3m4"
down_revision: Union[str, None] = "p8h9i0j1k2l3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column(
        "strategy_config",
        "id",
        server_default=sa.text("gen_random_uuid()"),
    )


def downgrade() -> None:
    op.alter_column(
        "strategy_config",
        "id",
        server_default=None,
    )
