"""스크리닝 상세 비즈니스 로직"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.disclosure.repositories import DisclosureRepository
from app.domains.disclosure.score_utils import normalize_score_100
from app.domains.scan_detail.models import ScanDetail
from app.domains.scan_detail.repositories import ScanDetailRepository
from app.domains.scan_detail.schemas import PipelineEntryResponse


class ScanDetailService:
    def __init__(self, db: AsyncSession, trading_mode: str = "mock") -> None:
        self._db = db
        self._repo = ScanDetailRepository(db, trading_mode=trading_mode)
        self._disclosure_repo = DisclosureRepository(db, trading_mode=trading_mode)

    async def get_pipeline_entries(
        self,
        pipeline_id: str,
        scan_log_id: str | None = None,
    ) -> list[PipelineEntryResponse]:
        """파이프라인 단일 그룹의 엔트리들 + 매칭 Disclosure 결합.

        scan_log_id 를 주면 해당 ScanLog 의 시간 윈도우(다음 같은 전략의 ScanLog
        직전까지)로 슬라이스해 반환한다 — 실시간 전략에서 한 종목의 하루 누적
        파이프라인을 특정 스크리닝 사이클로 잘라 보여줄 때 사용.
        """
        entries = await self._repo.find_by_pipeline(pipeline_id, scan_log_id=scan_log_id)
        if not entries:
            return []

        stock_codes = {e.stock_code for e in entries}
        latest_scan_time = max(e.created_at for e in entries)
        disclosures = await self._disclosure_repo.find_latest_by_stock_codes(
            stock_codes,
            before=latest_scan_time,
        )

        return [self._merge(entry, disclosures.get(entry.stock_code)) for entry in entries]

    @staticmethod
    def _merge(entry: ScanDetail, disclosure) -> PipelineEntryResponse:
        return PipelineEntryResponse(
            id=entry.id,
            scan_log_id=entry.scan_log_id,
            stock_code=entry.stock_code,
            stock_name=entry.stock_name,
            phase=entry.phase,
            signals=entry.signals,
            block_reason=entry.block_reason,
            score=entry.score,
            detail=entry.detail,
            ai_decision_id=entry.ai_decision_id,
            price_at_event=entry.price_at_event,
            price_after_5m=entry.price_after_5m,
            price_after_10m=entry.price_after_10m,
            context=entry.context,
            strategy_type=entry.strategy_type,
            pipeline_id=entry.pipeline_id,
            created_at=entry.created_at,
            disclosure_id=disclosure.id if disclosure else None,
            ai_score=normalize_score_100(disclosure.ai_score, disclosure.entry_score) if disclosure else None,
            ai_reasoning=disclosure.ai_reasoning if disclosure else None,
            exclude_reason=disclosure.exclude_reason if disclosure else None,
            entry_score=normalize_score_100(disclosure.ai_score, disclosure.entry_score) if disclosure else None,
        )
