"""데이트레이딩 종목 스크리너

5분 간격으로 거래대금/등락률/거래량/스프레드 기준으로
장중 모멘텀 종목을 선별한다.
"""

from dataclasses import dataclass
from datetime import datetime

import structlog

from app.common.market.timezone import now_kst
from app.domains.screener.filters.derivative_etf import DerivativeEtfFilter
from app.external.kis.domestic_stock import KisDomesticStock

logger = structlog.get_logger()

# 정규 장 시간 (09:00 ~ 15:30 = 390분) — RVOL-TOD 경과율 정규화 기준.
_MARKET_OPEN_MIN = 9 * 60
_MARKET_DURATION_MIN = (15 * 60 + 30) - _MARKET_OPEN_MIN
# 장 극초반(09:00~09:20)에 경과율이 0에 수렴해 분모가 폭발하는 것을 막는 하한.
_MIN_ELAPSED_FRAC = 0.05


def _time_normalized_volume_ratio(today_volume: int, prev_volume: int, now_min: int) -> float:
    """RVOL-TOD(Time-of-Day Relative Volume) 근사 — 시간 보정 거래량 배율.

    거래량은 장 초반·마감에 자연히 몰리므로 `당일누적 / 전일종일`을 그대로 쓰면
    오전장에는 문턱(기본 2.0)을 구조적으로 넘지 못한다. 전일 종일거래량을 장
    경과율로 스케일해 "이 시각 기준 평소 대비 거래량 배율"로 보정한다.

    elapsed_frac = (장 시작 후 경과분 / 390), today / (prev × elapsed_frac).
    장 마감(경과율 1.0) 시점에는 보정 없는 원래 공식과 수렴한다.

    경과율은 일중 거래량 분포(U자형)를 반영하지 않는 선형 근사다 — 오전장을
    약간 후하게 본다. ORB 전략이 오전장 위주임을 감안한 의도된 편향.
    """
    if prev_volume <= 0:
        return 0.0
    elapsed = now_min - _MARKET_OPEN_MIN
    elapsed_frac = min(1.0, max(_MIN_ELAPSED_FRAC, elapsed / _MARKET_DURATION_MIN))
    expected_volume = prev_volume * elapsed_frac
    if expected_volume <= 0:
        return 0.0
    return today_volume / expected_volume


@dataclass
class DayTradingCandidate:
    stock_code: str
    stock_name: str
    current_price: int
    change_rate: float
    volume_ratio: float
    trading_value: int


class DayTradingScanner:
    """데이트레이딩 종목 스크리닝"""

    def __init__(self, config: dict | None = None) -> None:
        cfg = config or {}
        self._min_trading_value: int = cfg.get("min_trading_value", 30_000_000_000)
        self._min_volume_ratio: float = cfg.get("min_volume_change_ratio", 2.0)
        self._min_change_rate: float = cfg.get("min_change_rate", 0.02)
        self._max_change_rate: float = cfg.get("max_change_rate", 0.10)
        self._max_spread_pct: float = cfg.get("max_spread_pct", 0.01)
        self._scan_pool_size: int = cfg.get("scan_pool_size", 100)
        # 순위분석 API는 파생ETF·인버스·레버리지·ETN을 걸러주지 않으므로
        # universe 단계에서 제외한다(스크리너 경유하는 scalping_vwap 과 동일 기준).
        self._derivative_filter = DerivativeEtfFilter()

    async def scan(
        self,
        kis_stock: KisDomesticStock,
        held_codes: set[str] | None = None,
        blocked_codes: set[str] | None = None,
        now: datetime | None = None,
    ) -> tuple[list[DayTradingCandidate], dict[str, int], int]:
        """스크리닝 1회 실행. held_codes/blocked_codes는 제외.

        now: RVOL-TOD 경과율 정규화 기준 시각 (미지정 시 현재 KST).

        Returns:
            (candidates, rejection_counts, checked) 튜플.
            rejection_counts 키: change_rate, volume_ratio, trading_value, spread
        """
        held = held_codes or set()
        blocked = blocked_codes or set()
        ref = now or now_kst()
        now_min = ref.hour * 60 + ref.minute
        rejection_counts: dict[str, int] = {
            "derivative_etf": 0,
            "change_rate": 0,
            "volume_ratio": 0,
            "trading_value": 0,
            "spread": 0,
        }

        rank_items = []
        change_count = 0
        vol_count = 0
        try:
            change_rank = await kis_stock.get_change_rank(is_upper=True)
            change_count = len(change_rank)
            rank_items.extend(change_rank)
        except Exception as e:
            logger.warning("데이트레이딩 등락률 조회 실패", error=str(e), strategy="daytrading")
        try:
            vol_rank = await kis_stock.get_volume_rank()
            vol_count = len(vol_rank)
            seen = {r.stock_code for r in rank_items}
            rank_items.extend(r for r in vol_rank if r.stock_code not in seen)
        except Exception as e:
            logger.warning("데이트레이딩 거래량 조회 실패", error=str(e), strategy="daytrading")

        if change_count == 0:
            logger.warning(
                "데이트레이딩 등락률 빈 응답 — 거래량만으로 스캔",
                volume_count=vol_count,
                strategy="daytrading",
            )

        if not rank_items:
            return [], rejection_counts, 0

        candidates: list[DayTradingCandidate] = []

        for item in rank_items[: self._scan_pool_size]:
            stock_code = item.stock_code
            if stock_code in held or stock_code in blocked:
                continue

            # 파생ETF·인버스·레버리지·ETN 제외 (매매 불가/universe 부적합)
            if not self._derivative_filter.passes(item):
                rejection_counts["derivative_etf"] += 1
                continue

            change_rate = float(item.change_rate or 0) / 100
            if change_rate < self._min_change_rate or change_rate > self._max_change_rate:
                rejection_counts["change_rate"] += 1
                continue

            prev_volume = int(item.prev_volume or 0)
            today_volume = int(item.volume or 0)
            if prev_volume <= 0:
                rejection_counts["volume_ratio"] += 1
                continue
            # RVOL-TOD: 장 경과율로 보정한 거래량 배율 (오전장 구조적 차단 방지)
            volume_ratio = _time_normalized_volume_ratio(today_volume, prev_volume, now_min)
            if volume_ratio < self._min_volume_ratio:
                rejection_counts["volume_ratio"] += 1
                continue

            # 거래대금/스프레드는 추가 API 호출이 필요하므로 후보에 대해서만 조회
            try:
                price_data = await kis_stock.get_price(stock_code)
                trading_value = price_data.trading_value
                if trading_value < self._min_trading_value:
                    rejection_counts["trading_value"] += 1
                    continue

                asking = await kis_stock.get_asking_price(stock_code)
                if asking.ask_prices and asking.bid_prices and asking.bid_prices[0] > 0:
                    spread = (asking.ask_prices[0] - asking.bid_prices[0]) / asking.bid_prices[0]
                    if spread > self._max_spread_pct:
                        rejection_counts["spread"] += 1
                        continue

                candidates.append(
                    DayTradingCandidate(
                        stock_code=stock_code,
                        stock_name=item.stock_name or stock_code,
                        current_price=price_data.current_price,
                        change_rate=change_rate,
                        volume_ratio=volume_ratio,
                        trading_value=trading_value,
                    )
                )
            except Exception as e:
                logger.debug("데이트레이딩 개별 평가 실패", stock_code=stock_code, error=str(e))

        candidates.sort(key=lambda c: c.trading_value, reverse=True)
        checked = min(self._scan_pool_size, len(rank_items))
        logger.info(
            "데이트레이딩 스캔 완료",
            checked=checked,
            passed=len(candidates),
            rejections=rejection_counts,
            strategy="daytrading",
        )
        return candidates, rejection_counts, checked
