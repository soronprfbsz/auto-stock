"""전략 간 신호 통합 — 종목별 대표 전략 선정.

같은 종목에 여러 전략 신호가 있을 때 한 전략만 매수하도록 대표를 선정한다.
우선순위: entry_score > capital_allocation_pct > created_at (빠른 것).
"""

from dataclasses import dataclass
from datetime import datetime

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.logging.scan_detail_logger import record_scan_detail
from app.domains.disclosure.models import Disclosure
from app.domains.scan_detail.models import ScanDetail

logger = structlog.get_logger()


GROUP_1 = frozenset({"pullback", "closing_price", "breakout"})
GROUP_2 = frozenset({"swing", "swing_rsi_momentum"})

# 대표 선정에서 밀린 후보의 종결 phase.
PHASE_DUPLICATE_BLOCK = "duplicate_block"


_PREFIX_TO_STRATEGY = {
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
    # 탈락 기록(scan_detail)용 부가 정보 — 대표 선정 우선순위에는 관여하지 않는다.
    stock_name: str = ""
    trading_mode: str = "real"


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

    - free_issue 이벤트 전략: event_type으로 판정 (자체 파이프라인 — 대표선정 그룹 밖)
    - 종가 계열: rcept_no의 prefix로 판정
    - 스윙 RSI: report_nm에 '[RSI모멘텀' 포함
    - 그 외 DART 원본 공시: swing
    """
    if disclosure.event_type == "free_issue":
        return "free_issue"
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
                    stock_name=r.corp_name or r.stock_code,
                    trading_mode=r.trading_mode,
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
        # 탈락 기록은 락 해제 후 별도 트랜잭션에서 — FOR UPDATE 구간 안에서 commit 하면
        # 중복 대표 선정을 막는 동시성 보장이 깨진다.
        await self._record_dropped_candidates(candidates, set(representative_ids))
        return len(representative_ids)

    async def _record_dropped_candidates(
        self,
        candidates: list[CandidateEntry],
        winner_ids: set[str],
    ) -> None:
        """대표로 뽑히지 못한 후보의 스캔 파이프라인에 duplicate_block 을 이어 붙인다.

        탈락 후보는 진입 루프에 아예 도달하지 않는다(각 엔진의 _restore_candidates_from_db
        가 is_representative=True 만 조회). 그래서 종결 phase 가 남지 않고, 스크리닝 상세
        화면에서 파이프라인이 ai_pass("AI 승인")에서 끝나 체결된 것처럼 보였다.
        """
        winners = {c.stock_code: c for c in candidates if c.disclosure_id in winner_ids}
        recorded = 0
        for c in candidates:
            if c.disclosure_id in winner_ids:
                continue
            winner = winners.get(c.stock_code)
            if winner is None:
                continue
            scan_log_id, pipeline_id = await self._resolve_pipeline_for(c)
            if not scan_log_id or not pipeline_id:
                continue  # 이 후보를 만든 스캔 파이프라인이 없다(DART 원본 공시 등)
            # 대표 선정은 15:19~15:25 매 분 재실행된다 — 같은 파이프라인엔 1회만 남긴다.
            already = await self._db.scalar(
                select(ScanDetail.id)
                .where(
                    ScanDetail.pipeline_id == pipeline_id,
                    ScanDetail.phase == PHASE_DUPLICATE_BLOCK,
                )
                .limit(1)
            )
            if already:
                continue
            await record_scan_detail(
                self._db,
                scan_log_id=scan_log_id,
                stock_code=c.stock_code,
                stock_name=c.stock_name,
                phase=PHASE_DUPLICATE_BLOCK,
                block_reason=(
                    f"대표 선정 탈락 — {winner.strategy_type}(score {winner.entry_score:.0f})가 우선 "
                    f"(본 전략 score {c.entry_score:.0f})"
                ),
                score=c.entry_score,
                trading_mode=c.trading_mode,
                strategy_type=c.strategy_type,
                pipeline_id=pipeline_id,
            )
            recorded += 1
        if recorded:
            await self._db.commit()
            logger.info("대표 선정 탈락 기록", count=recorded)

    async def _resolve_pipeline_for(self, c: CandidateEntry) -> tuple[str | None, str | None]:
        """이 후보를 만든 스캔의 (scan_log_id, pipeline_id).

        공용 resolve_latest_pipeline 과 달리 후보 등록(Disclosure.created_at) 이후에
        기록된 파이프라인만 본다. 날짜 제한이 없으면 오늘 스캔되지 않은 종목의 탈락 사유가
        며칠 전 파이프라인에 붙어, 과거 기록에 거짓 종결 상태를 만든다.
        스캔은 Disclosure 를 먼저 커밋하고 scan_detail 을 뒤에 남기므로 이 하한이 성립한다.
        """
        for phase in ("ai_pass", "candidate"):
            row = (
                await self._db.execute(
                    select(ScanDetail.scan_log_id, ScanDetail.pipeline_id)
                    .where(
                        ScanDetail.stock_code == c.stock_code,
                        ScanDetail.strategy_type == c.strategy_type,
                        ScanDetail.phase == phase,
                        ScanDetail.trading_mode == c.trading_mode,
                        ScanDetail.pipeline_id.isnot(None),
                        ScanDetail.created_at >= c.created_at,
                    )
                    .order_by(ScanDetail.created_at.desc())
                    .limit(1)
                )
            ).first()
            if row:
                return row.scan_log_id, row.pipeline_id
        return None, None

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
