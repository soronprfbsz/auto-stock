"""EntryRepresentativeSelector 단위/통합 테스트"""

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.domains.scan_detail.models import ScanDetail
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
        assert GROUP_1.isdisjoint(GROUP_2)


class TestExtractStrategyType:
    @staticmethod
    def _d(rcept_no: str = "", report_nm: str = "", event_type: str | None = None) -> SimpleNamespace:
        # event_type 은 Disclosure 모델의 실제 컬럼 — 스텁에서 빼면 _extract_strategy_type
        # 첫 분기(free_issue 판정)에서 AttributeError 가 난다.
        return SimpleNamespace(rcept_no=rcept_no, report_nm=report_nm, event_type=event_type)

    def test_free_issue_by_event_type(self):
        """free_issue 는 rcept_no prefix 가 아니라 event_type 으로 판정한다."""
        assert _extract_strategy_type(self._d(rcept_no="20260723000456", event_type="free_issue")) == "free_issue"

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


# ─────────────────────────────────────────────────────────────────────────────
# 대표 선정 탈락 관측성
#
# 탈락 후보는 진입 루프에 아예 도달하지 않아(_restore_candidates_from_db 가
# is_representative=True 만 조회) scan_detail 에 종결 phase 가 남지 않았다. 그 결과
# 스크리닝 상세 화면에서 파이프라인이 "AI 승인"(초록)에서 끝나 체결된 것처럼 보였다.
# 탈락 시점에 duplicate_block 을 기존 파이프라인에 이어 붙여 사유를 남긴다.
# ─────────────────────────────────────────────────────────────────────────────


async def _seed_pipeline(
    db_session,
    stock_code: str,
    strategy_type: str,
    phase: str = "ai_pass",
    created_at: datetime | None = None,
) -> str:
    """해당 종목·전략의 스캔 파이프라인(candidate→phase)을 심고 pipeline_id 반환.

    실제 스캔은 Disclosure 를 먼저 커밋하고 scan_detail 을 뒤에 남기므로, 기본값도
    sample_disclosures 보다 나중 시각으로 둔다.
    """
    pipeline_id = str(uuid4())
    scan_log_id = str(uuid4())
    stamp = created_at or (datetime.now(timezone.utc) + timedelta(minutes=1))
    for p in ("candidate", phase):
        db_session.add(
            ScanDetail(
                id=str(uuid4()),
                scan_log_id=scan_log_id,
                stock_code=stock_code,
                stock_name=stock_code,
                phase=p,
                strategy_type=strategy_type,
                pipeline_id=pipeline_id,
                trading_mode="mock",
                created_at=stamp,
            )
        )
    await db_session.commit()
    return pipeline_id


async def _duplicate_blocks(db_session, pipeline_id: str) -> list[ScanDetail]:
    return list(
        (
            await db_session.execute(
                select(ScanDetail).where(
                    ScanDetail.pipeline_id == pipeline_id,
                    ScanDetail.phase == "duplicate_block",
                )
            )
        )
        .scalars()
        .all()
    )


class TestLoserObservability:
    @pytest.mark.asyncio
    async def test_loser_gets_duplicate_block_step(self, db_session, sample_disclosures):
        """AAA 는 breakout(90) 이 pullback(80) 을 이긴다 → pullback 파이프라인에 사유가 남는다."""
        pipeline_id = await _seed_pipeline(db_session, "AAA", "pullback")
        selector = EntryRepresentativeSelector(
            db=db_session,
            allocations={"pullback": 0.30, "breakout": 0.15},
        )
        await selector.select_for_group(GROUP_1, "20260413")

        rows = await _duplicate_blocks(db_session, pipeline_id)
        assert len(rows) == 1
        assert rows[0].stock_code == "AAA"
        assert rows[0].strategy_type == "pullback"
        # 사유에 승자 전략과 양쪽 점수가 드러나야 화면에서 왜 밀렸는지 읽힌다.
        assert "breakout" in rows[0].block_reason
        assert "90" in rows[0].block_reason
        assert "80" in rows[0].block_reason

    @pytest.mark.asyncio
    async def test_winner_pipeline_untouched(self, db_session, sample_disclosures):
        pipeline_id = await _seed_pipeline(db_session, "AAA", "breakout")
        selector = EntryRepresentativeSelector(
            db=db_session,
            allocations={"pullback": 0.30, "breakout": 0.15},
        )
        await selector.select_for_group(GROUP_1, "20260413")

        assert await _duplicate_blocks(db_session, pipeline_id) == []

    @pytest.mark.asyncio
    async def test_idempotent_across_retries(self, db_session, sample_disclosures):
        """대표 선정은 15:19~15:25 매 분 재실행된다 — 탈락 기록은 1회만 남아야 한다."""
        pipeline_id = await _seed_pipeline(db_session, "AAA", "pullback")
        selector = EntryRepresentativeSelector(
            db=db_session,
            allocations={"pullback": 0.30, "breakout": 0.15},
        )
        await selector.select_for_group(GROUP_1, "20260413")
        await selector.select_for_group(GROUP_1, "20260413")
        await selector.select_for_group(GROUP_1, "20260413")

        assert len(await _duplicate_blocks(db_session, pipeline_id)) == 1

    @pytest.mark.asyncio
    async def test_no_prior_pipeline_is_noop(self, db_session, sample_disclosures):
        """스캔 파이프라인이 없는 후보(예: DART 원본 공시)는 조용히 건너뛴다."""
        selector = EntryRepresentativeSelector(
            db=db_session,
            allocations={"pullback": 0.30, "breakout": 0.15},
        )
        await selector.select_for_group(GROUP_1, "20260413")

        rows = (
            (await db_session.execute(select(ScanDetail).where(ScanDetail.phase == "duplicate_block"))).scalars().all()
        )
        assert list(rows) == []

    @pytest.mark.asyncio
    async def test_stale_pipeline_not_touched(self, db_session, sample_disclosures):
        """오늘 스캔되지 않은 종목의 과거 파이프라인에 오늘 탈락 사유를 붙이면 안 된다."""
        stale_id = await _seed_pipeline(
            db_session,
            "AAA",
            "pullback",
            created_at=datetime.now(timezone.utc) - timedelta(days=3),
        )
        selector = EntryRepresentativeSelector(
            db=db_session,
            allocations={"pullback": 0.30, "breakout": 0.15},
        )
        await selector.select_for_group(GROUP_1, "20260413")

        assert await _duplicate_blocks(db_session, stale_id) == []

    @pytest.mark.asyncio
    async def test_loser_disclosure_exclude_reason_untouched(self, db_session, sample_disclosures):
        """exclude_reason 은 free_issue/swing 이 필터 조건으로 읽는 컬럼이라 건드리지 않는다."""
        await _seed_pipeline(db_session, "AAA", "pullback")
        selector = EntryRepresentativeSelector(
            db=db_session,
            allocations={"pullback": 0.30, "breakout": 0.15},
        )
        await selector.select_for_group(GROUP_1, "20260413")

        row = (
            await db_session.execute(select(Disclosure).where(Disclosure.rcept_no == "pullback_AAA_20260413"))
        ).scalar_one()
        assert row.exclude_reason is None
