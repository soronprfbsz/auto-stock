"""tighten closing_price scanner high_change_min 0.07 -> 0.12

Revision ID: o7g8h9i0j1k2
Revises: n6f7a8b9c0d1
Create Date: 2026-05-18 12:00:00.000000

Dante(Core) 종가베팅 실거래 15건(real+mock) 분석 결과, 당일 고가변동률
(장중 급등 강도)이 winner/loser 를 가장 강하게 가르는 지표였다.
high_change < 12% 구간은 1승5패(승률 17%), ≥12% 구간은 6승3패(승률 67%).
약한 급등(7~11%)은 익일 갭상승 동력이 부족해 손절 -5% 로 직행하는 경우가 많다.
seed 기본값을 0.12 로 올렸으나 seed 는 기존 row 를 갱신하지 않으므로
운영 DB 의 closing_price_strategy config 를 직접 갱신한다.
"""

from typing import Sequence, Union

from alembic import op

revision: str = "o7g8h9i0j1k2"
down_revision: Union[str, None] = "n6f7a8b9c0d1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        UPDATE strategy_config
        SET config = jsonb_set(config, '{scanner,high_change_min}', '0.12')
        WHERE name = 'closing_price_strategy'
    """)


def downgrade() -> None:
    op.execute("""
        UPDATE strategy_config
        SET config = jsonb_set(config, '{scanner,high_change_min}', '0.07')
        WHERE name = 'closing_price_strategy'
    """)
