"""스크리닝 상세 DB 접근"""

from datetime import datetime

from sqlalchemy import case, select
from sqlalchemy import func as sa_func
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.utils.strategy_filter import parse_strategy_types
from app.domains.scan_detail.models import ScanDetail
from app.domains.scan_log.models import ScanLog

PIPELINE_PHASES = [
    "signal",
    "ai_pass",
    "ai_block",
    "quality_pass",
    "quality_block",
    "risk_block",
    "max_holdings_block",
    "already_holding",
    "price_block",
    "order_failed",
    "entry",
]

# 매매 파이프라인이 아니라 사후 분석용으로만 적재되는 phase — 스캔 상세 조회에서
# 기본 제외한다(daytrading 유니버스 전수 스냅샷이 스캔당 수십 건이라 UI 를 덮는다).
# 명시적으로 `phase=` 를 지정하면 그대로 조회된다.
INSTRUMENTATION_PHASES = ["universe_snapshot"]


class ScanDetailRepository:
    def __init__(self, db: AsyncSession, trading_mode: str = "mock") -> None:
        self._db = db
        self._trading_mode = trading_mode

    async def find_by_scan_log(self, scan_log_id: str, phase: str | None = None) -> list:
        """특정 스캔 로그의 상세 조회"""
        query = (
            select(ScanDetail, ScanLog.strategy_type.label("log_strategy_type"))
            .join(ScanLog, ScanDetail.scan_log_id == ScanLog.id, isouter=True)
            .where(
                ScanDetail.scan_log_id == scan_log_id,
                ScanDetail.trading_mode == self._trading_mode,
            )
        )

        if phase:
            query = query.where(ScanDetail.phase == phase)
        else:
            query = query.where(ScanDetail.phase.notin_(INSTRUMENTATION_PHASES))

        query = query.order_by(ScanDetail.created_at.desc())
        return (await self._db.execute(query)).all()

    async def find_cross_scan_phases(
        self,
        codes: set[str],
        scan_log_id: str,
        lookback: datetime,
        scan_time: datetime,
    ) -> list:
        """이전 스캔의 파이프라인 진행 보충 조회"""
        query = (
            select(ScanDetail, ScanLog.strategy_type.label("log_strategy_type"))
            .join(ScanLog, ScanDetail.scan_log_id == ScanLog.id, isouter=True)
            .where(
                ScanDetail.stock_code.in_(codes),
                ScanDetail.scan_log_id != scan_log_id,
                ScanDetail.phase.in_(PIPELINE_PHASES),
                ScanDetail.trading_mode == self._trading_mode,
                ScanDetail.created_at >= lookback,
                ScanDetail.created_at <= scan_time,
            )
            .order_by(ScanDetail.created_at.desc())
        )
        return (await self._db.execute(query)).all()

    async def find_by_stock_paginated(
        self,
        stock_code: str,
        strategy_type: str | None = None,
        phase: str | None = None,
        from_dt: datetime | None = None,
        to_dt: datetime | None = None,
        page: int = 1,
        per_page: int = 50,
    ) -> tuple[list, int]:
        """종목별 파이프라인 이력 페이징 조회"""
        effective_strategy = sa_func.coalesce(
            ScanDetail.strategy_type,
            ScanLog.strategy_type,
        )

        base = (
            select(ScanDetail, ScanLog.strategy_type.label("log_strategy_type"))
            .join(ScanLog, ScanDetail.scan_log_id == ScanLog.id, isouter=True)
            .where(ScanDetail.stock_code == stock_code, ScanDetail.trading_mode == self._trading_mode)
        )
        count_base = (
            select(sa_func.count())
            .select_from(ScanDetail)
            .join(ScanLog, ScanDetail.scan_log_id == ScanLog.id, isouter=True)
            .where(ScanDetail.stock_code == stock_code, ScanDetail.trading_mode == self._trading_mode)
        )

        types = parse_strategy_types(strategy_type)
        if types:
            cond = effective_strategy == types[0] if len(types) == 1 else effective_strategy.in_(types)
            base = base.where(cond)
            count_base = count_base.where(cond)
        if phase:
            base = base.where(ScanDetail.phase == phase)
            count_base = count_base.where(ScanDetail.phase == phase)
        else:
            base = base.where(ScanDetail.phase.notin_(INSTRUMENTATION_PHASES))
            count_base = count_base.where(ScanDetail.phase.notin_(INSTRUMENTATION_PHASES))
        if from_dt:
            base = base.where(ScanDetail.created_at >= from_dt)
            count_base = count_base.where(ScanDetail.created_at >= from_dt)
        if to_dt:
            base = base.where(ScanDetail.created_at < to_dt)
            count_base = count_base.where(ScanDetail.created_at < to_dt)

        total = (await self._db.execute(count_base)).scalar() or 0
        results = (
            await self._db.execute(
                base.order_by(ScanDetail.created_at.desc()).offset((page - 1) * per_page).limit(per_page)
            )
        ).all()

        return results, total

    async def find_candidates_paginated(
        self,
        strategy_type: str | None = None,
        phase_filter: list[str] | None = None,
        from_dt: datetime | None = None,
        to_dt: datetime | None = None,
        page: int = 1,
        per_page: int = 20,
    ) -> tuple[list, int]:
        """pipeline_id별 최심 phase 기준 후보 종목 통합 조회"""
        # Phase 깊이 순서 (높을수록 파이프라인 진행이 깊음)
        phase_order = case(
            (ScanDetail.phase == "entry", 10),
            (ScanDetail.phase == "entry_approved", 10),
            (ScanDetail.phase == "ai_pass", 7),
            (ScanDetail.phase == "score_pass", 7),
            (ScanDetail.phase == "quality_pass", 6),
            (ScanDetail.phase == "ai_block", 5),
            (ScanDetail.phase == "score_block", 5),
            (ScanDetail.phase == "quality_block", 4),
            (ScanDetail.phase == "signal", 3),
            (ScanDetail.phase == "candidate", 1),
            else_=2,
        )

        # 기본 필터
        base = [
            ScanDetail.trading_mode == self._trading_mode,
            ScanDetail.pipeline_id.isnot(None),
        ]
        if strategy_type:
            types = parse_strategy_types(strategy_type)
            if types:
                base.append(ScanDetail.strategy_type.in_(types))
        if from_dt:
            base.append(ScanDetail.created_at >= from_dt)
        if to_dt:
            base.append(ScanDetail.created_at <= to_dt)

        # 서브쿼리: pipeline_id 내에서 phase 깊이 + 시간순 정렬
        sub = (
            select(
                ScanDetail.stock_code,
                ScanDetail.stock_name,
                ScanDetail.strategy_type,
                ScanDetail.pipeline_id,
                ScanDetail.phase,
                ScanDetail.score,
                ScanDetail.block_reason,
                ScanDetail.detail,
                ScanDetail.price_at_event,
                ScanDetail.created_at,
                sa_func.count().over(partition_by=ScanDetail.pipeline_id).label("phase_count"),
                sa_func.row_number()
                .over(
                    partition_by=ScanDetail.pipeline_id,
                    order_by=(phase_order.desc(), ScanDetail.created_at.desc()),
                )
                .label("rn"),
            ).where(*base)
        ).subquery()

        # pipeline별 최상위 1건 선택
        query = select(sub).where(sub.c.rn == 1)

        # 결과에 대한 phase 필터
        if phase_filter:
            query = query.where(sub.c.phase.in_(phase_filter))

        # 중요 이벤트 우선: 매수(entry) > 필터통과/후보 감지 > 차단/기타
        latest_phase_priority = case(
            (sub.c.phase.in_(["entry", "entry_approved"]), 0),
            (sub.c.phase.in_(["score_pass", "ai_pass", "quality_pass", "candidate"]), 1),
            else_=2,
        )
        query = query.order_by(latest_phase_priority.asc(), sub.c.created_at.desc())

        # 총 건수
        count_q = select(sa_func.count()).select_from(query.subquery())
        total = (await self._db.execute(count_q)).scalar() or 0

        # 페이징
        query = query.offset((page - 1) * per_page).limit(per_page)
        result = await self._db.execute(query)
        return result.all(), total

    async def find_by_pipeline(
        self,
        pipeline_id: str,
        scan_log_id: str | None = None,
    ) -> list[ScanDetail]:
        """pipeline_id 에 속한 ScanDetail 을 시간 오름차순으로 반환.

        scan_log_id 가 주어지면 해당 ScanLog.scanned_at 부터 같은 strategy_type 의
        다음 ScanLog.scanned_at 직전까지로 시간 범위를 슬라이스한다. 같은 종목이
        여러 스크리닝 사이클에 걸쳐 누적된 파이프라인을 특정 사이클의 윈도우로
        잘라 보여줄 때 사용 (실시간 전략 — scalping/daytrading).

        scan_log_id 가 없으면 기존처럼 전체 파이프라인 반환 (예약형 호환).
        """
        if scan_log_id is None:
            query = (
                select(ScanDetail)
                .where(
                    ScanDetail.pipeline_id == pipeline_id,
                    ScanDetail.trading_mode == self._trading_mode,
                )
                .order_by(ScanDetail.created_at.asc())
            )
            return list((await self._db.execute(query)).scalars().all())

        # 시작 시각 + 같은 strategy_type 의 다음 scan_log scanned_at 조회
        anchor = (
            await self._db.execute(
                select(ScanLog.scanned_at, ScanLog.strategy_type, ScanLog.trading_mode).where(
                    ScanLog.id == scan_log_id,
                )
            )
        ).first()
        if anchor is None:
            return []
        start_at, strategy_type, anchor_mode = anchor
        # trading_mode 가 다르면 슬라이스 의미 없음 — 빈 결과 (보안 가드)
        if anchor_mode != self._trading_mode:
            return []

        next_scanned_at = (
            await self._db.execute(
                select(ScanLog.scanned_at)
                .where(
                    ScanLog.strategy_type == strategy_type,
                    ScanLog.trading_mode == self._trading_mode,
                    ScanLog.scanned_at > start_at,
                )
                .order_by(ScanLog.scanned_at.asc())
                .limit(1)
            )
        ).scalar_one_or_none()

        conditions = [
            ScanDetail.pipeline_id == pipeline_id,
            ScanDetail.trading_mode == self._trading_mode,
            ScanDetail.created_at >= start_at,
        ]
        if next_scanned_at is not None:
            conditions.append(ScanDetail.created_at < next_scanned_at)

        query = select(ScanDetail).where(*conditions).order_by(ScanDetail.created_at.asc())
        return list((await self._db.execute(query)).scalars().all())
