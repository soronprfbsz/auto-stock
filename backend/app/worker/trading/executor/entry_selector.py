"""전략 간 신호 통합 — 종목별 대표 전략 선정.

같은 종목에 여러 전략 신호가 있을 때 한 전략만 매수하도록 대표를 선정한다.
우선순위: entry_score > capital_allocation_pct > created_at (빠른 것).
"""

from dataclasses import dataclass
from datetime import datetime

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.disclosure.models import Disclosure

logger = structlog.get_logger()


GROUP_1 = frozenset({"pullback", "closing_price", "breakout"})
GROUP_2 = frozenset({"swing", "swing_rsi_momentum", "swing_ma20_pullback"})


_PREFIX_TO_STRATEGY = {
    # ma20_pullback 은 rcept_no="ma20_pullback_..." 로 시작 — "pullback_" 와 충돌하지 않지만
    # 의도를 명확히 하기 위해 별도 항목으로 둔다.
    "ma20_pullback": "swing_ma20_pullback",
    "pullback": "pullback",
    "closing": "closing_price",
    "breakout": "breakout",
}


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
        """그룹 내 종목 대표 선정 → is_representative=True 마킹. 선정 수 반환.

        동시성: 후보 row를 SELECT ... FOR UPDATE 로 잠근 뒤 update + commit.
        다른 트랜잭션의 동일 row 동시 처리(중복 대표 선정)를 차단한다.
        """
        rows = (
            (
                await self._db.execute(
                    select(Disclosure)
                    .where(
                        Disclosure.rcept_dt == today,
                        Disclosure.is_actionable == True,  # noqa: E712
                    )
                    .with_for_update()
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
                update(Disclosure).where(Disclosure.id.in_(representative_ids)).values(is_representative=True)
            )
        # 락은 commit 시점에 해제 — representative_ids 가 비어 있어도 commit 호출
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
