"""수동 스캔 → Disclosure 등록 헬퍼 테스트."""

from datetime import datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.common.market.timezone import KST
from app.domains.disclosure.models import Disclosure
from app.domains.setting import routers as setting_routers


@pytest.fixture
def patch_external_calls(monkeypatch):
    """헬퍼가 의존하는 외부 호출(SettingRepository, ensure_stock_registered)을 무력화."""

    async def _fake_find_config_id(self, strategy_type: str):
        return None  # FK는 nullable

    async def _fake_ensure_stock(db, stock_code, stock_name, kis_stock=None):
        return None

    monkeypatch.setattr(
        "app.domains.setting.repositories.SettingRepository.find_config_id_by_strategy_type",
        _fake_find_config_id,
    )
    monkeypatch.setattr(
        "app.common.stock.resolver.ensure_stock_registered",
        _fake_ensure_stock,
    )


def _make_candidate(stock_code: str, stock_name: str, score: float, current_price: int, detail: str = "test detail"):
    return SimpleNamespace(
        stock_code=stock_code,
        stock_name=stock_name,
        score=score,
        current_price=current_price,
        detail=detail,
    )


@pytest.mark.asyncio
async def test_register_manual_scan_disclosures_inserts_rows(db_session, patch_external_calls):
    candidates = [
        _make_candidate("005930", "삼성전자", 80, 70000),
        _make_candidate("000660", "SK하이닉스", 75, 130000),
    ]

    registered = await setting_routers._register_manual_scan_disclosures(
        db_session, "closing_price", candidates, "mock"
    )

    assert registered == 2

    today_str = datetime.now(KST).strftime("%Y%m%d")
    rows = (await db_session.execute(select(Disclosure))).scalars().all()
    assert len(rows) == 2

    by_code = {row.stock_code: row for row in rows}
    assert by_code["005930"].rcept_no == f"closing_005930_{today_str}"
    assert by_code["005930"].rcept_dt == today_str
    assert by_code["005930"].is_actionable is True
    assert by_code["005930"].trading_mode == "mock"
    assert by_code["005930"].scan_price == 70000
    assert by_code["005930"].corp_name == "삼성전자"
    assert by_code["005930"].report_nm.startswith("[종가베팅]")
    assert by_code["005930"].event_type == "other"
    assert by_code["000660"].rcept_no == f"closing_000660_{today_str}"


@pytest.mark.asyncio
async def test_register_manual_scan_disclosures_skips_duplicates(db_session, patch_external_calls):
    today_str = datetime.now(KST).strftime("%Y%m%d")
    db_session.add(
        Disclosure(
            id=str(uuid4()),
            rcept_no=f"breakout_005930_{today_str}",
            stock_code="005930",
            corp_name="삼성전자",
            report_nm="[돌파추격] 자동 스캔",
            rcept_dt=today_str,
            corp_cls="Y",
            is_actionable=True,
            trading_mode="mock",
        )
    )
    await db_session.commit()

    candidates = [
        _make_candidate("005930", "삼성전자", 80, 70000),  # 중복
        _make_candidate("000660", "SK하이닉스", 75, 130000),  # 신규
    ]

    registered = await setting_routers._register_manual_scan_disclosures(db_session, "breakout", candidates, "mock")

    assert registered == 1

    rows = (await db_session.execute(select(Disclosure))).scalars().all()
    rcept_nos = {row.rcept_no for row in rows}
    assert rcept_nos == {
        f"breakout_005930_{today_str}",
        f"breakout_000660_{today_str}",
    }


@pytest.mark.asyncio
async def test_register_manual_scan_disclosures_unsupported_strategy_returns_zero(db_session, patch_external_calls):
    candidates = [_make_candidate("005930", "삼성전자", 80, 70000)]

    registered = await setting_routers._register_manual_scan_disclosures(db_session, "swing", candidates, "mock")

    assert registered == 0
    rows = (await db_session.execute(select(Disclosure))).scalars().all()
    assert rows == []


@pytest.mark.asyncio
async def test_register_manual_scan_disclosures_uses_correct_prefix_per_strategy(db_session, patch_external_calls):
    today_str = datetime.now(KST).strftime("%Y%m%d")

    for strategy, expected_prefix, expected_tag in [
        ("closing_price", "closing", "[종가베팅]"),
        ("breakout", "breakout", "[돌파추격]"),
        ("pullback", "pullback", "[눌림목반등]"),
    ]:
        # 각 전략마다 다른 종목으로 테스트 (rcept_no unique 제약 회피)
        code = {"closing_price": "111111", "breakout": "222222", "pullback": "333333"}[strategy]
        candidates = [_make_candidate(code, f"테스트{code}", 70, 50000)]

        registered = await setting_routers._register_manual_scan_disclosures(db_session, strategy, candidates, "mock")
        assert registered == 1

        row = (await db_session.execute(select(Disclosure).where(Disclosure.stock_code == code))).scalar_one()
        assert row.rcept_no == f"{expected_prefix}_{code}_{today_str}"
        assert row.report_nm.startswith(expected_tag)


@pytest.mark.asyncio
async def test_register_manual_scan_disclosures_empty_candidates_returns_zero(db_session, patch_external_calls):
    registered = await setting_routers._register_manual_scan_disclosures(db_session, "closing_price", [], "mock")

    assert registered == 0
    rows = (await db_session.execute(select(Disclosure))).scalars().all()
    assert rows == []
