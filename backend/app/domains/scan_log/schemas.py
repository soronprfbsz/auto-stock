"""스크리닝 로그 Pydantic 스키마"""

from datetime import datetime

from app.common.schema import CamelModel


class StrategyFunnelResponse(CamelModel):
    strategy_type: str
    strategy_label: str | None = None
    strategy_color: str | None = None
    total_scanned: int = 0
    candidates_found: int = 0
    filter_passed: int = 0
    candidates_passed: int = 0
    entries: int = 0
    latest_scanned_at: datetime | None = None


class ScanLogResponse(CamelModel):
    id: str
    strategy_config_id: str | None = None
    strategy_type: str
    scanned_at: datetime
    total_checked: int = 0
    candidates_found: int = 0
    filter_passed: int = 0
    candidates_passed: int = 0
    entries: int = 0
    status: str = "success"
    message: str = ""
    # 프론트에서 표시할 전략 라벨 (join)
    strategy_label: str | None = None
    strategy_color: str | None = None
