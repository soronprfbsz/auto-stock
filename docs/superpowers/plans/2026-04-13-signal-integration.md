# 전략 간 신호 통합 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 같은 종목에 여러 전략 신호가 있을 때 대표 전략만 매수하는 "신호 통합" 체계 구현.

**Architecture:** `Disclosure.is_representative` 컬럼 추가 + 그룹별 대표 선정 배치(`EntryRepresentativeSelector`) + 각 엔진 진입 로직에 `is_representative=True` 필터 추가. 그룹1(당일 종가)은 15:19, 그룹2(익일 스윙)는 16:10에 배치 실행.

**Tech Stack:** Python 3.12, SQLAlchemy async, Alembic, pytest + pytest-asyncio, PostgreSQL

**Spec:** `docs/superpowers/specs/2026-04-13-signal-integration-design.md`

---

## 파일 구조

| 구분 | 파일 | 역할 |
|------|------|------|
| **신규** | `backend/alembic/versions/j2b3c4d5e6f7_add_is_representative.py` | 마이그레이션 |
| **신규** | `backend/app/worker/trading/entry_representative_selector.py` | 대표 선정 순수 함수 + 클래스 |
| **신규** | `backend/tests/worker/trading/test_entry_representative_selector.py` | 단위 + 통합 테스트 |
| **수정** | `backend/app/domains/disclosure/models.py` | `is_representative` 컬럼 추가 |
| **수정** | `backend/app/worker/trading/multi_engine.py` | selector task 등록 + catchup |
| **수정** | `backend/app/worker/trading/strategy/pullback/engine.py` | `_restore_candidates_from_db`에 필터 추가 |
| **수정** | `backend/app/worker/trading/strategy/closing_price/engine.py` | 동일 |
| **수정** | `backend/app/worker/trading/strategy/swing/engine.py` | `_conditional_entry`, `_rsi_momentum_entry` 쿼리 수정 |

---

### Task 1: DB 마이그레이션 — Disclosure.is_representative 컬럼 추가

**Files:**
- Create: `backend/alembic/versions/j2b3c4d5e6f7_add_is_representative.py`
- Modify: `backend/app/domains/disclosure/models.py`

- [ ] **Step 1: 모델에 컬럼 추가**

`backend/app/domains/disclosure/models.py` 의 `trading_mode` 정의 라인 바로 앞에 다음 필드를 추가한다:

```python
    is_representative: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false", default=False, index=True,
    )
```

- [ ] **Step 2: 마이그레이션 파일 생성**

`backend/alembic/versions/j2b3c4d5e6f7_add_is_representative.py`:

```python
"""add is_representative to disclosure

Revision ID: j2b3c4d5e6f7
Revises: i1a2b3c4d5e6
Create Date: 2026-04-13 12:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "j2b3c4d5e6f7"
down_revision: Union[str, None] = "i1a2b3c4d5e6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "disclosure",
        sa.Column(
            "is_representative",
            sa.Boolean(),
            nullable=False,
            server_default="false",
        ),
    )
    op.create_index(
        "ix_disclosure_is_representative",
        "disclosure",
        ["is_representative"],
    )


def downgrade() -> None:
    op.drop_index("ix_disclosure_is_representative", table_name="disclosure")
    op.drop_column("disclosure", "is_representative")
```

- [ ] **Step 3: 마이그레이션 적용 테스트**

Run: `cd backend && uv run alembic upgrade head 2>&1 | tail -5`
Expected: `Running upgrade i1a2b3c4d5e6 -> j2b3c4d5e6f7`

- [ ] **Step 4: 롤백/재적용 확인**

Run: `cd backend && uv run alembic downgrade -1 && uv run alembic upgrade head 2>&1 | tail -5`
Expected: 오류 없이 다시 head

- [ ] **Step 5: 커밋**

```bash
git add backend/app/domains/disclosure/models.py backend/alembic/versions/j2b3c4d5e6f7_add_is_representative.py
git commit -m "feat(disclosure): is_representative 컬럼 추가"
```

---

### Task 2: 순수 함수 `select_representatives` + 테스트

**Files:**
- Create: `backend/app/worker/trading/entry_representative_selector.py`
- Create: `backend/tests/worker/trading/test_entry_representative_selector.py`

- [ ] **Step 1: 순수 함수 테스트 작성**

`backend/tests/worker/trading/test_entry_representative_selector.py`:

```python
"""EntryRepresentativeSelector 단위/통합 테스트"""

from datetime import datetime, timezone

import pytest

from app.worker.trading.entry_representative_selector import (
    CandidateEntry,
    GROUP_1,
    GROUP_2,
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
```

- [ ] **Step 2: 테스트 실행 — 실패 확인**

Run: `cd backend && uv run python -m pytest tests/worker/trading/test_entry_representative_selector.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.worker.trading.entry_representative_selector'`

- [ ] **Step 3: 순수 함수 구현**

`backend/app/worker/trading/entry_representative_selector.py`:

```python
"""전략 간 신호 통합 — 종목별 대표 전략 선정.

같은 종목에 여러 전략 신호가 있을 때 한 전략만 매수하도록 대표를 선정한다.
우선순위: entry_score > capital_allocation_pct > created_at (빠른 것).
"""

from dataclasses import dataclass
from datetime import datetime

# 통합 그룹 정의
GROUP_1 = frozenset({"pullback", "closing_price", "breakout"})  # 당일 종가
GROUP_2 = frozenset({"swing", "swing_rsi_momentum"})            # 익일 스윙


@dataclass
class CandidateEntry:
    stock_code: str
    strategy_type: str
    entry_score: float
    disclosure_id: str
    created_at: datetime


def _is_better(
    a: CandidateEntry,
    b: CandidateEntry,
    allocations: dict[str, float],
) -> bool:
    """a가 b보다 대표로 적합한지 판정.

    1순위: entry_score, 2순위: capital_allocation_pct, 3순위: 스캔 시각(빠른 것).
    """
    if a.entry_score != b.entry_score:
        return a.entry_score > b.entry_score
    a_alloc = allocations.get(a.strategy_type, 0.0)
    b_alloc = allocations.get(b.strategy_type, 0.0)
    if a_alloc != b_alloc:
        return a_alloc > b_alloc
    return a.created_at < b.created_at


def select_representatives(
    candidates: list[CandidateEntry],
    allocations: dict[str, float],
) -> list[str]:
    """종목별 대표 후보의 disclosure_id 목록 반환."""
    by_stock: dict[str, CandidateEntry] = {}
    for c in candidates:
        best = by_stock.get(c.stock_code)
        if best is None or _is_better(c, best, allocations):
            by_stock[c.stock_code] = c
    return [c.disclosure_id for c in by_stock.values()]
```

- [ ] **Step 4: 테스트 실행 — 통과 확인**

Run: `cd backend && uv run python -m pytest tests/worker/trading/test_entry_representative_selector.py -v`
Expected: 7 passed

- [ ] **Step 5: 커밋**

```bash
git add backend/app/worker/trading/entry_representative_selector.py backend/tests/worker/trading/test_entry_representative_selector.py
git commit -m "feat: select_representatives 순수 함수 추가"
```

---

### Task 3: EntryRepresentativeSelector 클래스 + DB 통합 테스트

**Files:**
- Modify: `backend/app/worker/trading/entry_representative_selector.py`
- Modify: `backend/tests/worker/trading/test_entry_representative_selector.py`

- [ ] **Step 1: 통합 테스트 추가**

`backend/tests/worker/trading/test_entry_representative_selector.py` 파일 끝에 추가:

```python
from uuid import uuid4
from datetime import timedelta

from sqlalchemy import select

from app.domains.disclosure.models import Disclosure
from app.worker.trading.entry_representative_selector import (
    EntryRepresentativeSelector,
)


@pytest.fixture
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
            await db_session.execute(
                select(Disclosure).where(Disclosure.is_representative == True)  # noqa: E712
            )
        ).scalars().all()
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
            await db_session.execute(
                select(Disclosure).where(Disclosure.is_representative == True)  # noqa: E712
            )
        ).scalars().all()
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
```

- [ ] **Step 2: 테스트 실행 — 실패 확인**

Run: `cd backend && uv run python -m pytest tests/worker/trading/test_entry_representative_selector.py::TestEntryRepresentativeSelector -v`
Expected: FAIL with `ImportError` about `EntryRepresentativeSelector`

- [ ] **Step 3: 클래스 구현**

`backend/app/worker/trading/entry_representative_selector.py` 파일 끝에 추가:

```python
import structlog
from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.disclosure.models import Disclosure

logger = structlog.get_logger()


# rcept_no prefix → strategy_type 매핑 (종가 계열만)
_PREFIX_TO_STRATEGY = {
    "pullback": "pullback",
    "closing": "closing_price",
    "breakout": "breakout",
}


def _extract_strategy_type(disclosure: Disclosure) -> str | None:
    """Disclosure에서 전략 타입 추출.

    - 종가 계열: rcept_no의 prefix로 판정
    - 스윙 RSI: report_nm에 '[RSI모멘텀' 포함
    - 그 외 DART 원본 공시: swing
    """
    rcept = disclosure.rcept_no or ""
    for prefix, strategy in _PREFIX_TO_STRATEGY.items():
        if rcept.startswith(f"{prefix}_"):
            return strategy
    report = disclosure.report_nm or ""
    if "[RSI모멘텀" in report:
        return "swing_rsi_momentum"
    return "swing"


class EntryRepresentativeSelector:
    """그룹별 종목 대표 선정 배치."""

    def __init__(self, db: AsyncSession, allocations: dict[str, float]) -> None:
        self._db = db
        self._allocations = allocations

    async def select_for_group(
        self,
        group: frozenset[str],
        today: str,
    ) -> int:
        """그룹 내 종목 대표 선정 → Disclosure.is_representative=True 마킹.

        선정된 row 수 반환. Idempotent.
        """
        rows = (
            (
                await self._db.execute(
                    select(Disclosure).where(
                        Disclosure.rcept_dt == today,
                        Disclosure.is_actionable == True,  # noqa: E712
                    )
                )
            )
            .scalars()
            .all()
        )
        candidates: list[CandidateEntry] = []
        for r in rows:
            st = _extract_strategy_type(r)
            if st not in group:
                continue
            candidates.append(
                CandidateEntry(
                    stock_code=r.stock_code,
                    strategy_type=st,
                    entry_score=float(r.entry_score or 0),
                    disclosure_id=r.id,
                    created_at=r.created_at,
                )
            )
        representative_ids = select_representatives(candidates, self._allocations)
        if representative_ids:
            await self._db.execute(
                update(Disclosure)
                .where(Disclosure.id.in_(representative_ids))
                .values(is_representative=True)
            )
            await self._db.commit()
        logger.info(
            "대표 선정 실행",
            group=sorted(group),
            today=today,
            candidates=len(candidates),
            representatives=len(representative_ids),
        )
        return len(representative_ids)

    async def already_selected(
        self,
        group: frozenset[str],
        today: str,
    ) -> bool:
        """해당 그룹의 오늘 배치가 이미 실행됐는지 확인."""
        rows = (
            (
                await self._db.execute(
                    select(Disclosure).where(
                        Disclosure.rcept_dt == today,
                        Disclosure.is_representative == True,  # noqa: E712
                    )
                )
            )
            .scalars()
            .all()
        )
        for r in rows:
            st = _extract_strategy_type(r)
            if st in group:
                return True
        return False
```

- [ ] **Step 4: 테스트 실행 — 통과 확인**

Run: `cd backend && uv run python -m pytest tests/worker/trading/test_entry_representative_selector.py -v`
Expected: 11 passed

- [ ] **Step 5: 커밋**

```bash
git add backend/app/worker/trading/entry_representative_selector.py backend/tests/worker/trading/test_entry_representative_selector.py
git commit -m "feat: EntryRepresentativeSelector 클래스 구현"
```

---

### Task 4: MultiStrategyEngine에 대표 선정 배치 task 통합

**Files:**
- Modify: `backend/app/worker/trading/multi_engine.py`

- [ ] **Step 1: import 추가**

`backend/app/worker/trading/multi_engine.py` 상단 import 섹션에 추가:

```python
from app.worker.trading.entry_representative_selector import (
    EntryRepresentativeSelector,
    GROUP_1,
    GROUP_2,
)
```

- [ ] **Step 2: 배치 + catchup 메서드 추가**

`MultiStrategyEngine` 클래스 내부 (`_run_cycle` 정의 다음 위치)에 두 메서드 추가:

```python
    async def _run_representative_selector(
        self,
        capital_manager,
    ) -> None:
        """15:19/16:10에 그룹별 대표 선정 실행 + 재시작 catchup."""
        from app.common.database import async_session_factory
        from app.common.market.timezone import now_kst

        db = async_session_factory()
        self._engine_sessions.append(db)
        selector = EntryRepresentativeSelector(
            db=db, allocations=capital_manager._allocations
        )

        await self._catchup_selection(selector)

        last_group1_date = ""
        last_group2_date = ""
        while True:
            try:
                now = now_kst()
                today = now.strftime("%Y%m%d")
                hhmm = now.hour * 100 + now.minute

                if hhmm == 1519 and last_group1_date != today:
                    if not await selector.already_selected(GROUP_1, today):
                        count = await selector.select_for_group(GROUP_1, today)
                        logger.info(
                            "그룹1 대표 선정 완료", count=count, date=today
                        )
                    last_group1_date = today

                if hhmm == 1610 and last_group2_date != today:
                    if not await selector.already_selected(GROUP_2, today):
                        count = await selector.select_for_group(GROUP_2, today)
                        logger.info(
                            "그룹2 대표 선정 완료", count=count, date=today
                        )
                    last_group2_date = today
            except asyncio.CancelledError:
                return
            except Exception as e:
                logger.error("대표 선정 배치 오류", error=str(e))
            await asyncio.sleep(30)

    async def _catchup_selection(
        self, selector: EntryRepresentativeSelector
    ) -> None:
        """재시작 시 놓친 배치 보정."""
        from app.common.market.timezone import now_kst

        now = now_kst()
        today = now.strftime("%Y%m%d")
        hhmm = now.hour * 100 + now.minute

        try:
            if 1519 <= hhmm <= 1530:
                if not await selector.already_selected(GROUP_1, today):
                    count = await selector.select_for_group(GROUP_1, today)
                    logger.warning(
                        "catchup 그룹1 대표 선정", count=count, hhmm=hhmm,
                    )
            if 1610 <= hhmm <= 2359:
                if not await selector.already_selected(GROUP_2, today):
                    count = await selector.select_for_group(GROUP_2, today)
                    logger.warning(
                        "catchup 그룹2 대표 선정", count=count, hhmm=hhmm,
                    )
        except Exception as e:
            logger.error("catchup 대표 선정 오류", error=str(e))
```

- [ ] **Step 3: `_run_cycle`에서 task 등록**

`_run_cycle()` 내부, `reconcile_task`를 생성하는 블록 직후에 selector_task 생성 코드를 추가한다:

```python
        selector_task = asyncio.create_task(
            self._run_representative_selector(capital_manager),
            name="representative-selector",
        )
```

그리고 `all_tasks` 리스트에 `selector_task`를 추가한다:

```python
        all_tasks = self._tasks + [
            reload_task,
            sync_task,
            backfill_task,
            reconcile_task,
            selector_task,
        ]
```

- [ ] **Step 4: 테스트 실행 (회귀 확인)**

Run: `cd backend && uv run python -m pytest tests/worker/trading/test_multi_engine.py tests/worker/trading/test_entry_representative_selector.py -v`
Expected: 모두 통과

- [ ] **Step 5: 커밋**

```bash
git add backend/app/worker/trading/multi_engine.py
git commit -m "feat: MultiEngine에 대표 선정 배치 task 등록"
```

---

### Task 5: pullback 엔진 — 대표 후보만 매수

**Files:**
- Modify: `backend/app/worker/trading/strategy/pullback/engine.py`

- [ ] **Step 1: `_restore_candidates_from_db` 쿼리에 필터 추가**

`backend/app/worker/trading/strategy/pullback/engine.py` 의 `_restore_candidates_from_db` 메서드 내부 쿼리를 찾아 교체한다.

기존:
```python
        result = await self._db.execute(
            select(Disclosure)
            .where(
                Disclosure.rcept_no.like(f"pullback_%_{today_str}"),
                Disclosure.is_actionable == True,  # noqa: E712
                Disclosure.entered_at.is_(None),
                Disclosure.trading_mode == self._trading_mode,
            )
            .order_by(Disclosure.entry_score.desc())
        )
```

변경:
```python
        result = await self._db.execute(
            select(Disclosure)
            .where(
                Disclosure.rcept_no.like(f"pullback_%_{today_str}"),
                Disclosure.is_actionable == True,  # noqa: E712
                Disclosure.is_representative == True,  # noqa: E712
                Disclosure.entered_at.is_(None),
                Disclosure.trading_mode == self._trading_mode,
            )
            .order_by(Disclosure.entry_score.desc())
        )
```

- [ ] **Step 2: `_closing_price_entry`가 항상 DB에서 재조회하도록 수정**

`_closing_price_entry` 메서드 내의 후보 로드 분기를 찾아 메모리 우선 로직을 제거한다.

기존:
```python
        if not self._candidates:
            self._candidates = await self._restore_candidates_from_db()
```

변경:
```python
        # 항상 DB에서 대표 후보만 재조회 (대표 선정 배치 이후 상태 반영)
        self._candidates = await self._restore_candidates_from_db()
```

- [ ] **Step 3: 테스트 실행**

Run: `cd backend && uv run python -m pytest tests/worker/trading/ -k pullback -v --tb=short`
Expected: 기존 테스트 PASS (회귀 없음)

- [ ] **Step 4: 커밋**

```bash
git add backend/app/worker/trading/strategy/pullback/engine.py
git commit -m "feat(pullback): 대표 선정된 후보만 매수"
```

---

### Task 6: closing_price/breakout 엔진 — 대표 후보만 매수

**Files:**
- Modify: `backend/app/worker/trading/strategy/closing_price/engine.py`

- [ ] **Step 1: `_restore_candidates_from_db` 쿼리에 필터 추가**

`backend/app/worker/trading/strategy/closing_price/engine.py` 의 `_restore_candidates_from_db` 메서드 내 쿼리를 찾아 교체한다.

기존:
```python
        result = await self._db.execute(
            select(Disclosure)
            .where(
                Disclosure.rcept_no.like(f"{prefix}_%_{today_str}"),
                Disclosure.is_actionable == True,  # noqa: E712
                Disclosure.entered_at.is_(None),
                Disclosure.trading_mode == self._trading_mode,
            )
            .order_by(Disclosure.entry_score.desc())
        )
```

변경:
```python
        result = await self._db.execute(
            select(Disclosure)
            .where(
                Disclosure.rcept_no.like(f"{prefix}_%_{today_str}"),
                Disclosure.is_actionable == True,  # noqa: E712
                Disclosure.is_representative == True,  # noqa: E712
                Disclosure.entered_at.is_(None),
                Disclosure.trading_mode == self._trading_mode,
            )
            .order_by(Disclosure.entry_score.desc())
        )
```

- [ ] **Step 2: `_closing_price_entry`가 항상 DB에서 재조회하도록 수정**

기존:
```python
        if not self._candidates:
            self._candidates = await self._restore_candidates_from_db()
```

변경:
```python
        # 항상 DB에서 대표 후보만 재조회
        self._candidates = await self._restore_candidates_from_db()
```

- [ ] **Step 3: 테스트 실행**

Run: `cd backend && uv run python -m pytest tests/worker/trading/ -k "closing or breakout" -v --tb=short`
Expected: 기존 테스트 PASS

- [ ] **Step 4: 커밋**

```bash
git add backend/app/worker/trading/strategy/closing_price/engine.py
git commit -m "feat(closing_price/breakout): 대표 선정된 후보만 매수"
```

---

### Task 7: swing 엔진 — 공시 / RSI 모멘텀 모두 대표 필터 추가

**Files:**
- Modify: `backend/app/worker/trading/strategy/swing/engine.py`

- [ ] **Step 1: `_conditional_entry` 쿼리 수정 (공시 스윙)**

`backend/app/worker/trading/strategy/swing/engine.py` 의 `_conditional_entry` 메서드 내 `select(Disclosure)` 쿼리를 찾아 `is_representative` 조건을 추가한다.

기존:
```python
        candidates = (
            (
                await self._db.execute(
                    select(Disclosure)
                    .where(
                        Disclosure.is_actionable == True,  # noqa: E712
                        Disclosure.entered_at.is_(None),
                        Disclosure.trading_mode == self._trading_mode,
                    )
                    .order_by(Disclosure.ai_score.desc())
                )
            )
            .scalars()
            .all()
        )
```

변경:
```python
        candidates = (
            (
                await self._db.execute(
                    select(Disclosure)
                    .where(
                        Disclosure.is_actionable == True,  # noqa: E712
                        Disclosure.is_representative == True,  # noqa: E712
                        Disclosure.entered_at.is_(None),
                        Disclosure.trading_mode == self._trading_mode,
                    )
                    .order_by(Disclosure.ai_score.desc())
                )
            )
            .scalars()
            .all()
        )
```

- [ ] **Step 2: `_rsi_momentum_entry` 쿼리 수정**

동일 파일 내 `_rsi_momentum_entry` 메서드의 `select(Disclosure)` 쿼리도 동일하게 변경한다.

기존:
```python
        candidates = (
            (
                await self._db.execute(
                    select(Disclosure)
                    .where(
                        Disclosure.is_actionable == True,  # noqa: E712
                        Disclosure.entered_at.is_(None),
                        Disclosure.trading_mode == self._trading_mode,
                    )
                    .order_by(Disclosure.ai_score.desc())
                )
            )
            .scalars()
            .all()
        )
```

변경:
```python
        candidates = (
            (
                await self._db.execute(
                    select(Disclosure)
                    .where(
                        Disclosure.is_actionable == True,  # noqa: E712
                        Disclosure.is_representative == True,  # noqa: E712
                        Disclosure.entered_at.is_(None),
                        Disclosure.trading_mode == self._trading_mode,
                    )
                    .order_by(Disclosure.ai_score.desc())
                )
            )
            .scalars()
            .all()
        )
```

- [ ] **Step 3: 테스트 실행**

Run: `cd backend && uv run python -m pytest tests/worker/trading/ -k swing -v --tb=short`
Expected: 기존 테스트 PASS

- [ ] **Step 4: 커밋**

```bash
git add backend/app/worker/trading/strategy/swing/engine.py
git commit -m "feat(swing): 대표 선정된 후보만 매수"
```

---

### Task 8: 엔드-투-엔드 테스트

**Files:**
- Modify: `backend/tests/worker/trading/test_entry_representative_selector.py`

- [ ] **Step 1: E2E 테스트 추가**

`backend/tests/worker/trading/test_entry_representative_selector.py` 파일 끝에 추가:

```python
class TestCrossStrategyDedup:
    """같은 종목이 여러 전략 후보로 올 때 대표만 매수되는지 검증."""

    @pytest.mark.asyncio
    async def test_same_stock_breakout_wins_pullback_blocked(
        self, db_session, sample_disclosures
    ):
        """breakout(score 90)이 pullback(score 80)을 이기고 대표가 됨."""
        selector = EntryRepresentativeSelector(
            db=db_session,
            allocations={"pullback": 0.30, "breakout": 0.15},
        )
        await selector.select_for_group(GROUP_1, "20260413")

        pullback_row = (
            await db_session.execute(
                select(Disclosure).where(
                    Disclosure.rcept_no == "pullback_AAA_20260413"
                )
            )
        ).scalar_one()
        assert pullback_row.is_representative is False

        breakout_row = (
            await db_session.execute(
                select(Disclosure).where(
                    Disclosure.rcept_no == "breakout_AAA_20260413"
                )
            )
        ).scalar_one()
        assert breakout_row.is_representative is True

    @pytest.mark.asyncio
    async def test_group2_isolated_from_group1(
        self, db_session, sample_disclosures
    ):
        """그룹1 배치는 그룹2(스윙)에 영향 없음."""
        selector = EntryRepresentativeSelector(
            db=db_session, allocations={}
        )
        await selector.select_for_group(GROUP_1, "20260413")

        swing_row = (
            await db_session.execute(
                select(Disclosure).where(
                    Disclosure.rcept_no == "swing_CCC_20260413"
                )
            )
        ).scalar_one()
        assert swing_row.is_representative is False
```

- [ ] **Step 2: 테스트 실행**

Run: `cd backend && uv run python -m pytest tests/worker/trading/test_entry_representative_selector.py -v`
Expected: 13 passed

- [ ] **Step 3: 전체 관련 테스트 회귀 확인**

Run: `cd backend && uv run python -m pytest tests/worker/trading/ -q 2>&1 | tail -20`
Expected: 기존 스위트 회귀 없음

- [ ] **Step 4: 커밋**

```bash
git add backend/tests/worker/trading/test_entry_representative_selector.py
git commit -m "test: 신호 통합 E2E 테스트 추가"
```

---

### Task 9: 최종 통합 검증

- [ ] **Step 1: 마이그레이션 + 전체 테스트 실행**

Run: `cd backend && uv run alembic upgrade head && uv run python -m pytest tests/worker/trading/ -q 2>&1 | tail -10`
Expected: 모든 신규 테스트 PASS, 기존 회귀 없음

- [ ] **Step 2: 순환 참조/import 오류 확인**

Run: `cd backend && uv run python -c "from app.worker.trading.entry_representative_selector import EntryRepresentativeSelector, GROUP_1, GROUP_2, select_representatives; print('OK')"`
Expected: `OK`

- [ ] **Step 3: MultiEngine 모듈 import 검증**

Run: `cd backend && uv run python -c "from app.worker.trading.multi_engine import MultiStrategyEngine; print('OK')"`
Expected: `OK`
