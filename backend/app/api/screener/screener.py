"""실시간 종목 스크리닝 (KIS 순위분석 API 폴링 → 동적 구독 교체)"""

from datetime import datetime, timezone

import structlog

from app.api.screener.filters.base import ScreenerFilterBase
from app.api.screener.filters.price_momentum import PriceMomentumFilter
from app.api.screener.filters.volume_spike import VolumeSpikeFilter
from app.external.kis.domestic_stock import KisDomesticStock
from app.external.kis.models import RankItem

logger = structlog.get_logger()


class StockScreener:
    def __init__(self, kis_stock: KisDomesticStock, config: dict | None = None) -> None:
        self._kis = kis_stock
        cfg = config or {}
        self._polling_interval: int = cfg.get("polling_interval_sec", 300)
        self._max_candidates: int = cfg.get("max_candidates", 40)
        self._filters: list[ScreenerFilterBase] = [
            VolumeSpikeFilter(min_volume_change_rate=cfg.get("min_volume_change_rate", 100.0)),
            PriceMomentumFilter(
                min_change_rate=cfg.get("min_change_rate", 2.0),
                max_change_rate=cfg.get("max_change_rate", 15.0),
                max_price=cfg.get("max_price", 500000),
            ),
        ]
        self._candidates: list[RankItem] = []
        self._last_screened_at: datetime | None = None

    async def screen_once(self) -> list[RankItem]:
        volume_ranks: list[RankItem] = []
        change_ranks: list[RankItem] = []

        try:
            volume_ranks = await self._kis.get_volume_rank()
        except Exception as e:
            logger.error("거래량 순위 API 호출 실패", error=str(e))

        try:
            change_ranks = await self._kis.get_change_rank()
        except Exception as e:
            logger.warning("등락률 순위 API 호출 실패 (무시)", error=str(e))

        if not volume_ranks and not change_ranks:
            return self._candidates

        seen: set[str] = set()
        all_items: list[RankItem] = []
        for item in volume_ranks + change_ranks:
            if item.stock_code not in seen:
                seen.add(item.stock_code)
                all_items.append(item)
        filtered = [item for item in all_items if all(f.passes(item) for f in self._filters)]
        filtered.sort(key=lambda x: x.volume_change_rate, reverse=True)
        self._candidates = filtered[: self._max_candidates]
        self._last_screened_at = datetime.now(timezone.utc)
        logger.info(
            "종목 스크리닝 완료",
            total_checked=len(all_items),
            passed=len(self._candidates),
            codes=[c.stock_code for c in self._candidates[:5]],
        )
        return self._candidates

    @property
    def candidates(self) -> list[RankItem]:
        return self._candidates

    @property
    def last_screened_at(self) -> datetime | None:
        return self._last_screened_at

    @property
    def polling_interval(self) -> int:
        return self._polling_interval
