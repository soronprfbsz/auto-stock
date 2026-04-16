"""스크리닝 상세 Pydantic 스키마"""

from datetime import datetime

from app.common.schema import CamelModel


class ScanDetailResponse(CamelModel):
    id: str
    scan_log_id: str
    stock_code: str
    stock_name: str
    phase: str
    signals: list[str] | None = None
    block_reason: str | None = None
    score: float | None = None
    detail: str = ""
    ai_decision_id: str | None = None
    price_at_event: int | None = None
    price_after_5m: int | None = None
    price_after_10m: int | None = None
    context: dict | None = None
    strategy_type: str | None = None
    pipeline_id: str | None = None
    created_at: datetime


class CandidateSummaryResponse(CamelModel):
    """후보 종목 통합 요약 (pipeline_id별 최심 phase)"""

    stock_code: str
    stock_name: str
    strategy_type: str
    latest_phase: str
    latest_score: float | None = None
    latest_block_reason: str | None = None
    pipeline_id: str | None = None
    price_at_event: int | None = None
    latest_detail: str = ""
    latest_created_at: datetime
    phase_count: int = 0


class PipelineEntryResponse(CamelModel):
    """파이프라인 단일 엔트리 + 매칭된 Disclosure 결합 응답"""

    id: str
    scan_log_id: str
    stock_code: str
    stock_name: str
    phase: str
    signals: list[str] | None = None
    block_reason: str | None = None
    score: float | None = None
    detail: str = ""
    ai_decision_id: str | None = None
    price_at_event: int | None = None
    price_after_5m: int | None = None
    price_after_10m: int | None = None
    context: dict | None = None
    strategy_type: str | None = None
    pipeline_id: str | None = None
    created_at: datetime

    # 결합된 Disclosure 필드 (매칭 실패 시 None)
    disclosure_id: str | None = None
    ai_score: float | None = None
    ai_reasoning: str | None = None
    exclude_reason: str | None = None
    entry_score: float | None = None
