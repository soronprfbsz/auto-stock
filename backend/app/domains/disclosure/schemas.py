"""공시 분석 Pydantic 스키마"""

from datetime import datetime

from app.common.schema import CamelModel


class CollectResultResponse(CamelModel):
    collected: int = 0
    analyzed: int = 0
    actionable: int = 0
    message: str = ""


class DisclosureResponse(CamelModel):
    id: str
    rcept_no: str
    strategy_config_id: str | None = None
    stock_code: str
    corp_name: str
    report_nm: str
    rcept_dt: str
    event_type: str | None = None
    ai_score: float | None = None
    ai_sentiment: str | None = None
    ai_reasoning: str | None = None
    is_actionable: bool | None = False
    risk_flags: str | None = None
    exclude_reason: str | None = None
    entry_score: float | None = None
    scan_price: int | None = None
    entered_price: int | None = None
    entered_at: datetime | None = None
    exit_due_at: datetime | None = None
    created_at: datetime
