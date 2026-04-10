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
