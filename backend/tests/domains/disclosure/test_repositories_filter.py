"""DisclosureRepository 기본 필터 테스트"""

from datetime import datetime, time, timedelta
from uuid import uuid4

import pytest

from app.domains.disclosure.models import Disclosure
from app.domains.disclosure.repositories import DisclosureRepository


def _make_disclosure(
    *,
    rcept_no: str,
    is_actionable: bool,
    entered_at: datetime | None,
) -> Disclosure:
    return Disclosure(
        id=str(uuid4()),
        rcept_no=rcept_no,
        stock_code="005930",
        corp_name="삼성전자",
        report_nm="단일판매ㆍ공급계약체결",
        rcept_dt="20260415",
        corp_cls="Y",
        is_actionable=is_actionable,
        entered_at=entered_at,
        trading_mode="mock",
    )


@pytest.mark.asyncio
async def test_default_filter_returns_actionable_or_entered_today(db_session):
    today_start = datetime.combine(datetime.now().date(), time.min)
    yesterday = today_start - timedelta(days=1)

    actionable_old = _make_disclosure(rcept_no="A-actionable", is_actionable=True, entered_at=None)
    entered_today = _make_disclosure(
        rcept_no="B-entered-today",
        is_actionable=False,
        entered_at=today_start + timedelta(hours=10),
    )
    entered_yesterday = _make_disclosure(
        rcept_no="C-entered-yesterday",
        is_actionable=False,
        entered_at=yesterday,
    )
    excluded = _make_disclosure(rcept_no="D-excluded", is_actionable=False, entered_at=None)

    db_session.add_all([actionable_old, entered_today, entered_yesterday, excluded])
    await db_session.commit()

    repo = DisclosureRepository(db_session, trading_mode="mock")
    items, total = await repo.find_paginated(status=None)

    rcept_nos = {d.rcept_no for d in items}
    assert rcept_nos == {"A-actionable", "B-entered-today"}
    assert total == 2


@pytest.mark.asyncio
async def test_explicit_excluded_status_returns_only_excluded(db_session):
    actionable = _make_disclosure(rcept_no="A", is_actionable=True, entered_at=None)
    excluded = _make_disclosure(rcept_no="B", is_actionable=False, entered_at=None)
    db_session.add_all([actionable, excluded])
    await db_session.commit()

    repo = DisclosureRepository(db_session, trading_mode="mock")
    items, total = await repo.find_paginated(status="excluded")

    assert {d.rcept_no for d in items} == {"B"}
    assert total == 1
