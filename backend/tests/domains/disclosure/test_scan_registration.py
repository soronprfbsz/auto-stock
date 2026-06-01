"""자동 스캔 후보 → Disclosure 등록 공용 헬퍼 테스트.

회귀 가드: 장중 반복 스캔으로 같은 종목이 재선정돼도
`(rcept_no, trading_mode)` unique 제약 충돌(IntegrityError → 세션 롤백)이
발생하지 않아야 한다. (breakout 엔진 사이클 전체 실패의 근본 원인)
"""

from datetime import datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.common.market.timezone import KST
from app.domains.disclosure import scan_registration
from app.domains.disclosure.models import Disclosure


@pytest.fixture
def patch_ensure_stock(monkeypatch):
    async def _fake_ensure_stock(db, stock_code, stock_name, kis_stock=None):
        return None

    monkeypatch.setattr(scan_registration, "ensure_stock_registered", _fake_ensure_stock)


def _make_candidate(stock_code, stock_name, score, current_price, detail="test detail"):
    return SimpleNamespace(
        stock_code=stock_code,
        stock_name=stock_name,
        score=score,
        current_price=current_price,
        detail=detail,
    )


@pytest.mark.asyncio
async def test_inserts_rows(db_session, patch_ensure_stock):
    candidates = [
        _make_candidate("005930", "삼성전자", 80, 70000),
        _make_candidate("000660", "SK하이닉스", 75, 130000),
    ]

    registered = await scan_registration.register_scan_candidate_disclosures(
        db_session,
        prefix="breakout",
        tag="[돌파추격]",
        candidates=candidates,
        trading_mode="real",
        strategy_config_id=None,
    )
    await db_session.commit()

    assert registered == 2
    today_str = datetime.now(KST).strftime("%Y%m%d")
    rows = (await db_session.execute(select(Disclosure))).scalars().all()
    by_code = {r.stock_code: r for r in rows}
    assert by_code["005930"].rcept_no == f"breakout_005930_{today_str}"
    assert by_code["005930"].report_nm.startswith("[돌파추격]")
    assert by_code["005930"].scan_price == 70000
    assert by_code["005930"].trading_mode == "real"
    assert by_code["005930"].is_actionable is True


@pytest.mark.asyncio
async def test_skips_already_registered_same_day(db_session, patch_ensure_stock):
    """이전 사이클에 등록된 종목은 skip — 재스캔 시 unique 충돌 회피 (버그 재현 가드)."""
    today_str = datetime.now(KST).strftime("%Y%m%d")
    db_session.add(
        Disclosure(
            id=str(uuid4()),
            rcept_no=f"breakout_0148J0_{today_str}",
            stock_code="0148J0",
            corp_name="TIGER 코리아휴머노이드로봇산업",
            report_nm="[돌파추격] 이전 사이클",
            rcept_dt=today_str,
            corp_cls="Y",
            is_actionable=True,
            trading_mode="real",
        )
    )
    await db_session.commit()

    candidates = [
        _make_candidate("0148J0", "TIGER 코리아휴머노이드로봇산업", 72, 16015),  # 재선정(중복)
        _make_candidate("000660", "SK하이닉스", 75, 130000),  # 신규
    ]

    # 충돌 없이 정상 반환되어야 한다 (naive add 였다면 flush 시 IntegrityError)
    registered = await scan_registration.register_scan_candidate_disclosures(
        db_session,
        prefix="breakout",
        tag="[돌파추격]",
        candidates=candidates,
        trading_mode="real",
        strategy_config_id=None,
    )
    await db_session.commit()

    assert registered == 1
    rows = (await db_session.execute(select(Disclosure))).scalars().all()
    assert {r.rcept_no for r in rows} == {
        f"breakout_0148J0_{today_str}",
        f"breakout_000660_{today_str}",
    }


@pytest.mark.asyncio
async def test_dedupes_within_same_batch(db_session, patch_ensure_stock):
    """같은 배치 내 동일 종목 중복도 한 번만 등록 (동일 rcept_no flush 충돌 방어)."""
    candidates = [
        _make_candidate("005930", "삼성전자", 80, 70000),
        _make_candidate("005930", "삼성전자", 81, 70100),  # 같은 배치 중복
    ]

    registered = await scan_registration.register_scan_candidate_disclosures(
        db_session,
        prefix="pullback",
        tag="[눌림목반등]",
        candidates=candidates,
        trading_mode="mock",
        strategy_config_id=None,
    )
    await db_session.commit()

    assert registered == 1
    rows = (await db_session.execute(select(Disclosure))).scalars().all()
    assert len(rows) == 1


@pytest.mark.asyncio
async def test_empty_candidates_returns_zero(db_session, patch_ensure_stock):
    registered = await scan_registration.register_scan_candidate_disclosures(
        db_session,
        prefix="breakout",
        tag="[돌파추격]",
        candidates=[],
        trading_mode="real",
        strategy_config_id=None,
    )
    assert registered == 0
    rows = (await db_session.execute(select(Disclosure))).scalars().all()
    assert rows == []
