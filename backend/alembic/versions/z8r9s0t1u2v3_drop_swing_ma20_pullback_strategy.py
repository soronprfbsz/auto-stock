"""drop swing_ma20_pullback_strategy 행

Revision ID: z8r9s0t1u2v3
Revises: y7q8r9s0t1u2
Create Date: 2026-06-17 00:00:00.000000

swing_ma20_pullback 전략을 코드에서 완전히 제거함에 따라(엔진/스캐너/시드/프론트
전부 삭제) 운영 DB의 strategy_config 잔여 행도 제거한다. 비활성화(is_active=false)
상태로 남아 있던 행으로, 더는 이를 인스턴스화할 엔진 코드가 없어 정리한다.

데이터 정리 마이그레이션이라 downgrade는 복원하지 않는다(전략 코드가 이미 없어
행만 되살려도 동작 불가).
"""

from typing import Sequence, Union

from alembic import op

revision: str = "z8r9s0t1u2v3"
down_revision: Union[str, None] = "y7q8r9s0t1u2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("DELETE FROM strategy_config WHERE name = 'swing_ma20_pullback_strategy'")


def downgrade() -> None:
    # 데이터 정리 — 복원 불가(전략 코드가 제거됨).
    pass
