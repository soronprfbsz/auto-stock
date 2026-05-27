"""EntryRepresentativeSelector 단위/통합 테스트"""

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.worker.trading.executor.entry_selector import (
    GROUP_1,
    GROUP_2,
    CandidateEntry,
    _extract_strategy_type,
    select_representatives,
)


def _c(
    stock: str,
    strategy: str,
    score: float,
    created_minute: int,
    disclosure_id: str | None = None,
) -> CandidateEntry:
    return CandidateEntry(
        stock_code=stock,
        strategy_type=strategy,
        entry_score=score,
        disclosure_id=disclosure_id or f"{stock}_{strategy}",
        created_at=datetime(2026, 4, 13, 15, created_minute, 0, tzinfo=timezone.utc),
    )


class TestSelectRepresentatives:
    def test_empty_candidates_returns_empty(self):
        assert select_representatives([], {}) == []

    def test_different_stocks_all_selected(self):
        candidates = [
            _c("AAA", "pullback", 80.0, 0),
            _c("BBB", "breakout", 70.0, 0),
        ]
        result = select_representatives(candidates, {})
        assert set(result) == {"AAA_pullback", "BBB_breakout"}

    def test_same_stock_highest_score_wins(self):
        candidates = [
            _c("AAA", "pullback", 80.0, 0),
            _c("AAA", "breakout", 90.0, 1),
        ]
        result = select_representatives(candidates, {})
        assert result == ["AAA_breakout"]

    def test_same_score_higher_allocation_wins(self):
        candidates = [
            _c("AAA", "pullback", 80.0, 0),
            _c("AAA", "breakout", 80.0, 1),
        ]
        allocations = {"pullback": 0.30, "breakout": 0.15}
        result = select_representatives(candidates, allocations)
        assert result == ["AAA_pullback"]

    def test_same_score_same_allocation_earliest_wins(self):
        candidates = [
            _c("AAA", "pullback", 80.0, 0, disclosure_id="early"),
            _c("AAA", "breakout", 80.0, 5, disclosure_id="late"),
        ]
        allocations = {"pullback": 0.10, "breakout": 0.10}
        result = select_representatives(candidates, allocations)
        assert result == ["early"]

    def test_null_score_treated_as_zero(self):
        candidates = [
            _c("AAA", "pullback", 0.0, 0, disclosure_id="null_score"),
            _c("AAA", "breakout", 1.0, 1, disclosure_id="tiny_score"),
        ]
        result = select_representatives(candidates, {})
        assert result == ["tiny_score"]

    def test_group_constants(self):
        assert "pullback" in GROUP_1
        assert "closing_price" in GROUP_1
        assert "breakout" in GROUP_1
        assert "swing" in GROUP_2
        assert "swing_rsi_momentum" in GROUP_2
        assert "swing_ma20_pullback" in GROUP_2
        assert GROUP_1.isdisjoint(GROUP_2)


class TestExtractStrategyType:
    @staticmethod
    def _d(rcept_no: str = "", report_nm: str = "") -> SimpleNamespace:
        return SimpleNamespace(rcept_no=rcept_no, report_nm=report_nm)

    def test_ma20_pullback_classified_by_rcept_prefix(self):
        d = self._d(rcept_no="ma20_pullback_000590_20260527", report_nm="[MA20눌림목] MA20=-1.2%")
        assert _extract_strategy_type(d) == "swing_ma20_pullback"

    def test_ma20_not_misclassified_as_pullback_group1(self):
        # rcept "ma20_pullback_" 가 group1의 "pullback_" prefix로 오인되면 안 됨
        assert _extract_strategy_type(self._d(rcept_no="ma20_pullback_X_Y")) == "swing_ma20_pullback"

    def test_rsi_momentum_by_report_marker(self):
        assert (
            _extract_strategy_type(self._d(rcept_no="20260527000123", report_nm="[RSI모멘텀] x"))
            == "swing_rsi_momentum"
        )

    def test_group1_prefixes(self):
        assert _extract_strategy_type(self._d(rcept_no="pullback_AAA_x")) == "pullback"
        assert _extract_strategy_type(self._d(rcept_no="closing_AAA_x")) == "closing_price"
        assert _extract_strategy_type(self._d(rcept_no="breakout_AAA_x")) == "breakout"

    def test_dart_disclosure_defaults_to_swing(self):
        assert _extract_strategy_type(self._d(rcept_no="20260527000001", report_nm="주요사항보고서(수주)")) == "swing"


# ─────────────────────────────────────────────────────────────────────────────
# 통합 테스트 (in-memory SQLite)
# ─────────────────────────────────────────────────────────────────────────────

from datetime import timedelta
from uuid import uuid4

import pytest_asyncio
from sqlalchemy import select

from app.domains.disclosure.models import Disclosure
from app.worker.trading.executor.entry_selector import (
    EntryRepresentativeSelector,
)


@pytest_asyncio.fixture
async def sample_disclosures(db_session):
    """동일 종목 pullback/breakout + 단독 breakout + 스윙 샘플"""
    today = "20260413"
    now = datetime.now(timezone.utc)

    items = [
        Disclosure(
            id=str(uuid4()),
            rcept_no=f"pullback_AAA_{today}",
            stock_code="AAA",
            corp_name="가가",
            report_nm="[눌림목반등] 테스트",
            rcept_dt=today,
            corp_cls="Y",
            entry_score=80.0,
            is_actionable=True,
            trading_mode="mock",
            created_at=now,
        ),
        Disclosure(
            id=str(uuid4()),
            rcept_no=f"breakout_AAA_{today}",
            stock_code="AAA",
            corp_name="가가",
            report_nm="[돌파추격] 테스트",
            rcept_dt=today,
            corp_cls="Y",
            entry_score=90.0,
            is_actionable=True,
            trading_mode="mock",
            created_at=now + timedelta(seconds=10),
        ),
        Disclosure(
            id=str(uuid4()),
            rcept_no=f"breakout_BBB_{today}",
            stock_code="BBB",
            corp_name="나나",
            report_nm="[돌파추격] 테스트",
            rcept_dt=today,
            corp_cls="Y",
            entry_score=70.0,
            is_actionable=True,
            trading_mode="mock",
            created_at=now,
        ),
        Disclosure(
            id=str(uuid4()),
            rcept_no=f"swing_CCC_{today}",
            stock_code="CCC",
            corp_name="다다",
            report_nm="주요사항보고서(수주)",
            rcept_dt=today,
            corp_cls="Y",
            entry_score=25.0,
            is_actionable=True,
            trading_mode="mock",
            created_at=now,
        ),
    ]
    for d in items:
        db_session.add(d)
    await db_session.commit()
    return items


class TestEntryRepresentativeSelector:
    @pytest.mark.asyncio
    async def test_marks_representatives_group1(self, db_session, sample_disclosures):
        selector = EntryRepresentativeSelector(
            db=db_session,
            allocations={"pullback": 0.30, "breakout": 0.15},
        )
        count = await selector.select_for_group(GROUP_1, "20260413")
        assert count == 2

        rows = (
            (
                await db_session.execute(
                    select(Disclosure).where(Disclosure.is_representative == True)  # noqa: E712
                )
            )
            .scalars()
            .all()
        )
        reps = {r.stock_code: r.rcept_no for r in rows}
        assert reps == {
            "AAA": "breakout_AAA_20260413",
            "BBB": "breakout_BBB_20260413",
        }

    @pytest.mark.asyncio
    async def test_idempotent(self, db_session, sample_disclosures):
        selector = EntryRepresentativeSelector(
            db=db_session,
            allocations={"pullback": 0.30, "breakout": 0.15},
        )
        await selector.select_for_group(GROUP_1, "20260413")
        count2 = await selector.select_for_group(GROUP_1, "20260413")
        assert count2 == 2

        rows = (
            (
                await db_session.execute(
                    select(Disclosure).where(Disclosure.is_representative == True)  # noqa: E712
                )
            )
            .scalars()
            .all()
        )
        assert len(rows) == 2

    @pytest.mark.asyncio
    async def test_already_selected(self, db_session, sample_disclosures):
        selector = EntryRepresentativeSelector(
            db=db_session,
            allocations={"pullback": 0.30, "breakout": 0.15},
        )
        assert await selector.already_selected(GROUP_1, "20260413") is False
        await selector.select_for_group(GROUP_1, "20260413")
        assert await selector.already_selected(GROUP_1, "20260413") is True

    @pytest.mark.asyncio
    async def test_empty_group_returns_zero(self, db_session):
        selector = EntryRepresentativeSelector(db=db_session, allocations={})
        count = await selector.select_for_group(GROUP_1, "20260413")
        assert count == 0


class TestCrossStrategyDedup:
    @pytest.mark.asyncio
    async def test_same_stock_breakout_wins_pullback_blocked(self, db_session, sample_disclosures):
        selector = EntryRepresentativeSelector(
            db=db_session,
            allocations={"pullback": 0.30, "breakout": 0.15},
        )
        await selector.select_for_group(GROUP_1, "20260413")

        pullback_row = (
            await db_session.execute(select(Disclosure).where(Disclosure.rcept_no == "pullback_AAA_20260413"))
        ).scalar_one()
        assert pullback_row.is_representative is False

        breakout_row = (
            await db_session.execute(select(Disclosure).where(Disclosure.rcept_no == "breakout_AAA_20260413"))
        ).scalar_one()
        assert breakout_row.is_representative is True

    @pytest.mark.asyncio
    async def test_group2_isolated_from_group1(self, db_session, sample_disclosures):
        selector = EntryRepresentativeSelector(db=db_session, allocations={})
        await selector.select_for_group(GROUP_1, "20260413")

        swing_row = (
            await db_session.execute(select(Disclosure).where(Disclosure.rcept_no == "swing_CCC_20260413"))
        ).scalar_one()
        assert swing_row.is_representative is False


class TestSwingMa20InGroup2:
    @pytest.mark.asyncio
    async def test_ma20_pullback_candidate_marked_representative(self, db_session):
        """swing_ma20_pullback 후보가 GROUP_2 대표 선정에서 자기 정체성으로 선정돼야 한다.

        회귀 가드: GROUP_2 / _extract_strategy_type 가 ma20 을 인식하지 못하면 이 후보가
        대표로 안 찍히거나 'swing'으로 오분류돼 진입 파이프라인(funnel/매수)에서 누락된다.
        """
        today = "20260413"
        now = datetime.now(timezone.utc)
        db_session.add(
            Disclosure(
                id=str(uuid4()),
                rcept_no=f"ma20_pullback_DDD_{today}",
                stock_code="DDD",
                corp_name="라라",
                report_nm="[MA20눌림목] MA20=-1.2% vol=1.5× 반등 +0.8%",
                rcept_dt=today,
                corp_cls="Y",
                entry_score=60.0,
                is_actionable=True,
                trading_mode="mock",
                created_at=now,
            )
        )
        await db_session.commit()

        selector = EntryRepresentativeSelector(db=db_session, allocations={"swing_ma20_pullback": 0.1})
        count = await selector.select_for_group(GROUP_2, today)
        assert count == 1

        row = (
            await db_session.execute(select(Disclosure).where(Disclosure.rcept_no == f"ma20_pullback_DDD_{today}"))
        ).scalar_one()
        assert row.is_representative is True
        assert _extract_strategy_type(row) == "swing_ma20_pullback"
