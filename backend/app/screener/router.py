from fastapi import APIRouter

from app.common.schema import CamelModel

router = APIRouter()


class ScreenerStatusResponse(CamelModel):
    is_running: bool
    candidate_count: int
    last_screened_at: str | None
    candidates: list[dict]


_screener_ref: dict = {"instance": None}


def set_screener_ref(screener) -> None:
    _screener_ref["instance"] = screener


@router.get("/status", response_model=ScreenerStatusResponse)
async def get_screener_status():
    screener = _screener_ref["instance"]
    if not screener:
        return ScreenerStatusResponse(
            is_running=False,
            candidate_count=0,
            last_screened_at=None,
            candidates=[],
        )
    return ScreenerStatusResponse(
        is_running=True,
        candidate_count=len(screener.candidates),
        last_screened_at=screener.last_screened_at.isoformat() if screener.last_screened_at else None,
        candidates=[
            {
                "stockCode": c.stock_code,
                "stockName": c.stock_name,
                "currentPrice": c.current_price,
                "changeRate": c.change_rate,
                "volumeChangeRate": c.volume_change_rate,
            }
            for c in screener.candidates[:10]
        ],
    )
