"""실시간 종목 스크리닝 (KIS 순위분석 API 폴링 → 동적 구독 교체)"""

import time
from datetime import datetime, timezone

import structlog

from app.domains.screener.filters.base import ScreenerFilterBase
from app.domains.screener.filters.derivative_etf import DerivativeEtfFilter
from app.domains.screener.filters.price_momentum import PriceMomentumFilter
from app.domains.screener.filters.volume_spike import VolumeSpikeFilter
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
        self._momentum_exception_min_volume_change_rate: float = cfg.get(
            "momentum_exception_min_volume_change_rate", 150.0
        )
        self._momentum_exception_min_trading_value: int = cfg.get("momentum_exception_min_trading_value", 100_000_000)
        self._momentum_exception_max_spread_pct: float = cfg.get("momentum_exception_max_spread_pct", 0.025)
        self._quality_check_limit: int = cfg.get("quality_check_limit", 4)
        self._quality_cache_ttl_sec: int = cfg.get("quality_cache_ttl_sec", 180)
        self._candidate_retention_sec: int = cfg.get("candidate_retention_sec", 300)
        self._filters: list[ScreenerFilterBase] = [
            DerivativeEtfFilter(),
            VolumeSpikeFilter(min_volume_change_rate=cfg.get("min_volume_change_rate", 100.0)),
            PriceMomentumFilter(
                min_change_rate=cfg.get("min_change_rate", 2.0),
                max_change_rate=cfg.get("max_change_rate", 15.0),
                max_price=cfg.get("max_price", 500000),
                min_price=cfg.get("min_price", 0),
            ),
        ]
        self._candidates: list[RankItem] = []
        self._last_screened_at: datetime | None = None
        self._quality_cache: dict[str, tuple[float, int, float]] = {}
        self._last_total_checked: int = 0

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

        # API 응답 크기 로깅 — 스캔 풀이 예상보다 작을 때 원인 파악용
        if not change_ranks:
            logger.warning(
                "등락률 순위 빈 응답 — 거래량 순위만으로 스캔",
                volume_count=len(volume_ranks),
            )

        if not volume_ranks and not change_ranks:
            return self._candidates

        seen: set[str] = set()
        all_items: list[RankItem] = []
        for item in volume_ranks + change_ranks:
            if item.stock_code not in seen:
                seen.add(item.stock_code)
                all_items.append(item)
        self._last_total_checked = len(all_items)
        filtered = [item for item in all_items if all(f.passes(item) for f in self._filters)]
        filtered.sort(key=lambda x: x.volume_change_rate, reverse=True)
        filtered = await self._apply_quality_filters(filtered[: self._max_candidates])
        filtered = self._merge_recent_candidates(filtered)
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
        query_failures = 0
        for idx, item in enumerate(items):
            try:
                quality = self._get_cached_quality(item.stock_code)
                if quality is None and idx < self._quality_check_limit:
                    quality = await self._fetch_quality(item.stock_code)

                if quality is None:
                    if idx >= self._quality_check_limit:
                        logger.debug("스크리너 품질 조회 생략", stock_code=item.stock_code, rank=idx + 1)
                    else:
                        query_failures += 1
                    continue

                trading_value, spread = quality
                if not self._passes_quality_gate(item, trading_value, spread):
                    continue
            except Exception as e:
                query_failures += 1
                logger.warning("스크리너 품질 필터 조회 실패", stock_code=item.stock_code, error=str(e))
                continue

            results.append(item)
        if not results and query_failures > 0 and self._candidates:
            logger.warning(
                "스크리너 품질 조회 불안정으로 직전 후보 유지",
                failures=query_failures,
                preserved=len(self._candidates),
            )
            return self._candidates[: self._max_candidates]
        return results

    async def _fetch_quality(self, stock_code: str) -> tuple[int, float]:
        price_data = await self._kis.get_price(stock_code)
        trading_value = getattr(price_data, "trading_value", 0)

        asking = await self._kis.get_asking_price(stock_code)
        spread = 0.0
        if asking.ask_prices and asking.bid_prices and asking.bid_prices[0] > 0:
            spread = (asking.ask_prices[0] - asking.bid_prices[0]) / asking.bid_prices[0]

        self._quality_cache[stock_code] = (
            time.monotonic() + self._quality_cache_ttl_sec,
            trading_value,
            spread,
        )
        return trading_value, spread

    def _merge_recent_candidates(self, items: list[RankItem]) -> list[RankItem]:
        if not self._candidates or not self._last_screened_at:
            return items

        age = (datetime.now(timezone.utc) - self._last_screened_at).total_seconds()
        if age > self._candidate_retention_sec:
            return items

        merged: list[RankItem] = list(items)
        seen = {item.stock_code for item in merged}
        for prev in self._candidates:
            if len(merged) >= self._max_candidates:
                break
            if prev.stock_code in seen:
                continue
            merged.append(prev)
            seen.add(prev.stock_code)
        return merged

    def _get_cached_quality(self, stock_code: str) -> tuple[int, float] | None:
        cached = self._quality_cache.get(stock_code)
        if not cached:
            return None
        expires_at, trading_value, spread = cached
        if time.monotonic() >= expires_at:
            self._quality_cache.pop(stock_code, None)
            return None
        return trading_value, spread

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
    def last_total_checked(self) -> int:
        return self._last_total_checked

    @property
    def candidates(self) -> list[RankItem]:
        return self._candidates

    @property
    def last_screened_at(self) -> datetime | None:
        return self._last_screened_at

    @property
    def polling_interval(self) -> int:
        return self._polling_interval
