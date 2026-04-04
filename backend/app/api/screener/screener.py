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
        self._min_trading_value: int = cfg.get("min_trading_value", 300_000_000)
        self._max_spread_pct: float = cfg.get("max_spread_pct", 0.015)
        self._momentum_exception_min_change_rate: float = cfg.get("momentum_exception_min_change_rate", 3.0)
        self._momentum_exception_max_change_rate: float = cfg.get("momentum_exception_max_change_rate", 12.0)
        self._momentum_exception_min_volume_change_rate: float = cfg.get("momentum_exception_min_volume_change_rate", 150.0)
        self._momentum_exception_min_trading_value: int = cfg.get("momentum_exception_min_trading_value", 100_000_000)
        self._momentum_exception_max_spread_pct: float = cfg.get("momentum_exception_max_spread_pct", 0.025)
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
        filtered = await self._apply_quality_filters(filtered)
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

    async def _apply_quality_filters(self, items: list[RankItem]) -> list[RankItem]:
        """유동성/호가 품질로 후보를 추가 필터링한다."""
        results: list[RankItem] = []
        for item in items:
            try:
                price_data = await self._kis.get_price(item.stock_code)
                trading_value = getattr(price_data, "trading_value", 0)

                asking = await self._kis.get_asking_price(item.stock_code)
                spread = 0.0
                if asking.ask_prices and asking.bid_prices and asking.bid_prices[0] > 0:
                    spread = (asking.ask_prices[0] - asking.bid_prices[0]) / asking.bid_prices[0]
                    if not self._passes_quality_gate(item, trading_value, spread):
                        continue
                elif trading_value < self._min_trading_value:
                    continue
            except Exception as e:
                logger.warning("스크리너 품질 필터 조회 실패", stock_code=item.stock_code, error=str(e))
                continue

            results.append(item)
        return results

    def _passes_quality_gate(self, item: RankItem, trading_value: int, spread: float) -> bool:
        """일반 조건 또는 강한 모멘텀 예외 조건을 만족하면 통과."""
        regular_pass = trading_value >= self._min_trading_value and spread <= self._max_spread_pct
        if regular_pass:
            return True

        is_momentum_exception = (
            self._momentum_exception_min_change_rate <= item.change_rate <= self._momentum_exception_max_change_rate
            and item.volume_change_rate >= self._momentum_exception_min_volume_change_rate
            and trading_value >= self._momentum_exception_min_trading_value
            and spread <= self._momentum_exception_max_spread_pct
        )
        return is_momentum_exception

    @property
    def candidates(self) -> list[RankItem]:
        return self._candidates

    @property
    def last_screened_at(self) -> datetime | None:
        return self._last_screened_at

    @property
    def polling_interval(self) -> int:
        return self._polling_interval
