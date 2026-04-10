"""스크리너 Pydantic 스키마"""

from app.common.schema import CamelModel


class ScreenerStatusResponse(CamelModel):
    is_running: bool
    candidate_count: int
    last_screened_at: str | None
    candidates: list[dict]
