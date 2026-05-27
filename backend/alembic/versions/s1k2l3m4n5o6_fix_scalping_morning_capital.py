"""scalping_morning 자본비중을 0.05로 고정 (기존 운영 scalping 실제 비중과 일치)

Revision ID: s1k2l3m4n5o6
Revises: r0j1k2l3m4n5
Create Date: 2026-05-27 12:10:00.000000

r0j1k2l3m4n5 가 capital_allocation_pct=0.10 으로 먼저 배포된 파이프라인에서 적용됐을
경우(레이스)를 대비해, 운영 scalping 실제 비중(0.05)과 동일하도록 무조건 UPDATE 한다.
멱등(여러 번 실행해도 동일). 행이 없으면 0건 갱신으로 무해.
"""

from typing import Sequence, Union

from alembic import op

revision: str = "s1k2l3m4n5o6"
down_revision: Union[str, None] = "r0j1k2l3m4n5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        "UPDATE strategy_config "
        "SET config = jsonb_set(config, '{capital_allocation_pct}', '0.05') "
        "WHERE name = 'scalping_morning_strategy'"
    )


def downgrade() -> None:
    # 자본비중 보정은 되돌릴 의미가 없으므로 no-op.
    pass
