"""widen financial_statement.account_id 100 -> 300

Revision ID: c1a2b3d4e5f6
Revises: 84b9e94e9ae2
Create Date: 2026-07-24 00:35:00.000000

DART fnlttSinglAcntAll 의 표준 XBRL account_id 중 100자를 초과하는 것이 있어
(예: ifrs_CashFlowsUsedInObtainingControlOfSubsidiariesOrOtherBusinessesClassifiedAsInvestingActivities
= 98자, 더 긴 IFRS 확장 요소명은 100자 초과) 재무제표 라인 저장이 varchar(100)
StringDataRightTruncationError 로 실패, 해당 (종목,연도,보고서) 유닛이 통째로 롤백됐다.
20종목 리허설에서 SK하이닉스 2018 등에서 발견. account_id 를 300 으로 확대한다.
(합성키 account_nm[:90]#ord 는 100 이내라 무관 — 표준 XBRL id 가 원인.)
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c1a2b3d4e5f6"
down_revision: Union[str, None] = "84b9e94e9ae2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column(
        "financial_statement",
        "account_id",
        existing_type=sa.String(length=100),
        type_=sa.String(length=300),
        existing_nullable=False,
    )


def downgrade() -> None:
    op.alter_column(
        "financial_statement",
        "account_id",
        existing_type=sa.String(length=300),
        type_=sa.String(length=100),
        existing_nullable=False,
    )
