"""구 scalping·scalping_morning 전략 제거 (scalping_vwap로 대체)

Revision ID: t2l3m4n5o6p7
Revises: s1k2l3m4n5o6
Create Date: 2026-05-27 16:00:00.000000

구 `scalping`(틱 스캘핑)·`scalping_morning`(오전 눌림목/VWAP) 두 전략을 운영 DB에서
완전 제거한다. 두 전략 모두 이미 운영 중단(is_active=false) 상태이며, 신규
`scalping_vwap`(오전 VWAP 회귀 5분) 전략으로 대체된다(별도 마이그레이션에서 INSERT).

seeds.py에서도 두 시드 항목을 제거했으므로 신규 환경/reset 과 일치한다.

downgrade: 복원하지 않는다(no-op). 두 전략은 폐기 결정이며, 과거 등록 마이그레이션
(r0/s1)은 history로 보존된다. 필요 시 해당 마이그레이션으로 재현 가능.
"""

from typing import Sequence, Union

from alembic import op

revision: str = "t2l3m4n5o6p7"
down_revision: Union[str, None] = "s1k2l3m4n5o6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("DELETE FROM strategy_config WHERE name IN ('scalping_strategy', 'scalping_morning_strategy')")


def downgrade() -> None:
    # 의도적 no-op — 폐기된 전략은 복원하지 않는다. 재현이 필요하면 r0/s1 마이그레이션 참조.
    pass
