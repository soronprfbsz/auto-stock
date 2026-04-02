from datetime import datetime

from app.common.schema import CamelModel


class AiLogResponse(CamelModel):
    id: str
    stock_code: str
    stock_name: str | None = None
    strategy_type: str | None = None
    decision: str
    confidence: float | None = None
    indicator_snapshot: dict
    prompt_text: str
    response_text: str
    provider: str
    model: str
    token_usage_input: int | None = None
    token_usage_output: int | None = None
    cost_usd: float | None = None
    decided_at: datetime
    created_at: datetime
