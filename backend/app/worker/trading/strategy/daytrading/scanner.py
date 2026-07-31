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
from app.external.kis.models import RankItem
from app.worker.trading.strategy.daytrading.universe_snapshot import UniverseObservation

logger = structlog.get_logger()

# 정규 장 시간 (09:00 ~ 15:30 = 390분) — RVOL-TOD 경과율 정규화 기준.
_MARKET_OPEN_MIN = 9 * 60
_MARKET_DURATION_MIN = (15 * 60 + 30) - _MARKET_OPEN_MIN
# 장 극초반(09:00~09:20)에 경과율이 0에 수렴해 분모가 폭발하는 것을 막는 하한.
_MIN_ELAPSED_FRAC = 0.05


def _elapsed_fraction(now_min: int) -> float:
    """장 경과율 (0~1). 극초반 분모 폭발을 막는 하한으로 클램프."""
    elapsed = now_min - _MARKET_OPEN_MIN
    return min(1.0, max(_MIN_ELAPSED_FRAC, elapsed / _MARKET_DURATION_MIN))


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
    expected_volume = prev_volume * _elapsed_fraction(now_min)
    if expected_volume <= 0:
        return 0.0
    return today_volume / expected_volume


def _time_normalized_ratio_from_pct(prev_volume_rate_pct: float, now_min: int) -> float:
    """KIS `prdy_vrss_vol_rate`(당일누적/전일종일 ×100)를 같은 척도로 시간 보정한다.

    등락률순위 API(FHPST01700000)는 응답에 `prdy_vol` 이 없어 전일 거래량으로
    RVOL 을 계산할 수 없다. 현재가 조회(inquire-price)의 이 필드가 동일한 비율을
    이미 담고 있으므로 경과율 정규화만 같게 적용해 위 함수와 호환되게 만든다.

    0(또는 음수) = KIS 가 값을 주지 않은 것이므로 "거래량 0"이 아니라
    **판정 불가**를 뜻한다 — 호출부가 그렇게 분기해야 한다.
    """
    if prev_volume_rate_pct <= 0:
        return 0.0
    return (prev_volume_rate_pct / 100.0) / _elapsed_fraction(now_min)


@dataclass
class DayTradingCandidate:
    stock_code: str
    stock_name: str
    current_price: int
    change_rate: float
    # None = RVOL 판정 불가(두 KIS 소스 모두 전일 거래량 미제공). 0.0 으로 채우면
    # scan_detail 지표 분석에 가짜 0 클러스터가 생기므로 결측으로 남긴다.
    volume_ratio: float | None
    trading_value: int
    # 어느 순위 API 에서 온 종목인지 — "change_rank"(급등주) | "volume_rank".
    # 등락률순위 유니버스는 2026-07-30 까지 prev_volume=0 으로 전량 탈락했으므로,
    # 복원 효과를 손익으로 검증하려면 후보 출처가 기록돼 있어야 한다.
    universe: str = ""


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
        universe_sink: list[UniverseObservation] | None = None,
    ) -> tuple[list[DayTradingCandidate], dict[str, int], int]:
        """스크리닝 1회 실행. held_codes/blocked_codes는 제외.

        now: RVOL-TOD 경과율 정규화 기준 시각 (미지정 시 현재 KST).
        universe_sink: 지정하면 **게이트 판정과 무관하게** 평가한 전 종목의
            관측치를 여기에 append 한다(Stage 0 계측 전용, 매매 무영향).
            통과분만 봐서는 횡단면 랭킹을 검증할 수 없기 때문 —
            `universe_snapshot.py` 모듈 도크 참조.

        Returns:
            (candidates, rejection_counts, checked) 튜플.
            rejection_counts 키: derivative_etf, change_rate, volume_ratio,
            trading_value, spread, volume_unverified.
            `volume_unverified` 만은 **거부가 아니라 통과 건수**다 — 두 KIS 소스
            모두 전일 거래량을 안 줘 RVOL 판정을 못 한 종목(계측용).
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
            # 거부 아님 — RVOL 판정 불가로 게이트를 통과시킨 건수(아래 참조).
            "volume_unverified": 0,
        }

        # (RankItem, universe, 유니버스 내 순위) — universe 는 후보 출처 추적용(아래
        # dataclass 주석 참조), 순위는 Stage 0 스냅샷 피처. 순위는 **유니버스별**로
        # 매긴다 — 합집합 통짜 인덱스면 두 유니버스를 같은 척도로 비교할 수 없다.
        rank_items: list[tuple[RankItem, str, int]] = []
        change_count = 0
        vol_count = 0
        try:
            change_rank = await kis_stock.get_change_rank(is_upper=True)
            change_count = len(change_rank)
            rank_items.extend((r, "change_rank", i) for i, r in enumerate(change_rank, 1))
        except Exception as e:
            logger.warning("데이트레이딩 등락률 조회 실패", error=str(e), strategy="daytrading")
        try:
            vol_rank = await kis_stock.get_volume_rank()
            vol_count = len(vol_rank)
            seen = {r.stock_code for r, _, _ in rank_items}
            # 중복 제거 후에도 순위는 원본 API 위치를 유지한다(제거된 종목이 뒤 순위를 당기지 않게).
            rank_items.extend((r, "volume_rank", i) for i, r in enumerate(vol_rank, 1) if r.stock_code not in seen)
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

        for item, universe, universe_rank in rank_items[: self._scan_pool_size]:
            stock_code = item.stock_code
            change_rate = float(item.change_rate or 0) / 100

            # Stage 0 계측: 게이트 판정과 무관하게 전 종목을 남긴다. 아래에서 어디까지
            # 갔는지에 따라 gate/피처를 채워 넣는다(append 한 객체를 그대로 갱신).
            obs = UniverseObservation(
                stock_code=stock_code,
                stock_name=item.stock_name or stock_code,
                current_price=item.current_price,
                change_rate=change_rate,
                universe=universe,
                universe_rank=universe_rank,
                gate="unevaluated",  # 아래 각 분기에서 확정 — 미설정이 통과로 새지 않게
                volume=int(item.volume or 0),
                prev_volume=int(item.prev_volume or 0) or None,
            )
            if universe_sink is not None:
                universe_sink.append(obs)

            if stock_code in held:
                obs.gate = "already_held"
                continue
            if stock_code in blocked:
                obs.gate = "blocked"
                continue

            # 파생ETF·인버스·레버리지·ETN 제외 (매매 불가/universe 부적합)
            if not self._derivative_filter.passes(item):
                obs.gate = "derivative_etf"
                rejection_counts["derivative_etf"] += 1
                continue

            if change_rate < self._min_change_rate or change_rate > self._max_change_rate:
                obs.gate = "change_rate"
                rejection_counts["change_rate"] += 1
                continue

            prev_volume = int(item.prev_volume or 0)
            today_volume = int(item.volume or 0)
            volume_ratio: float | None = None
            if prev_volume > 0:
                # RVOL-TOD: 장 경과율로 보정한 거래량 배율 (오전장 구조적 차단 방지)
                volume_ratio = _time_normalized_volume_ratio(today_volume, prev_volume, now_min)
                obs.volume_ratio = volume_ratio
                if volume_ratio < self._min_volume_ratio:
                    obs.gate = "volume_ratio"
                    rejection_counts["volume_ratio"] += 1
                    continue
            # prev_volume 미제공 → 여기서 거부하지 않고 아래 get_price 응답으로 판정을 미룬다.
            # 등락률순위 API(FHPST01700000)는 응답에 `prdy_vol` 필드가 **아예 없어**
            # 항상 0이 온다. 예전처럼 이걸 "조건 미달"로 처리하면 급등주 유니버스가
            # 매 스캔 통째로 탈락한다(2026-07-30 발견 — 후보가 100% 거래량순위 출신이던 원인).

            # 거래대금/스프레드는 추가 API 호출이 필요하므로 후보에 대해서만 조회
            try:
                price_data = await kis_stock.get_price(stock_code)
                if volume_ratio is None:
                    # 대체 소스: inquire-price 의 전일 대비 거래량 비율(%)
                    volume_ratio = _time_normalized_ratio_from_pct(price_data.prev_volume_rate_pct, now_min)
                    if volume_ratio <= 0:
                        # 두 소스 모두 전일 거래량을 안 줌 → 미달로 단정하지 않고 통과·계측.
                        rejection_counts["volume_unverified"] += 1
                        volume_ratio = None
                    elif volume_ratio < self._min_volume_ratio:
                        obs.volume_ratio = volume_ratio
                        obs.gate = "volume_ratio"
                        rejection_counts["volume_ratio"] += 1
                        continue
                    obs.volume_ratio = volume_ratio

                trading_value = price_data.trading_value
                obs.trading_value = trading_value
                if trading_value < self._min_trading_value:
                    obs.gate = "trading_value"
                    rejection_counts["trading_value"] += 1
                    continue

                asking = await kis_stock.get_asking_price(stock_code)
                if asking.ask_prices and asking.bid_prices and asking.bid_prices[0] > 0:
                    spread = (asking.ask_prices[0] - asking.bid_prices[0]) / asking.bid_prices[0]
                    obs.spread_pct = spread
                    if spread > self._max_spread_pct:
                        obs.gate = "spread"
                        rejection_counts["spread"] += 1
                        continue

                obs.gate = "passed"
                candidates.append(
                    DayTradingCandidate(
                        stock_code=stock_code,
                        stock_name=item.stock_name or stock_code,
                        current_price=price_data.current_price,
                        change_rate=change_rate,
                        volume_ratio=volume_ratio,
                        trading_value=trading_value,
                        universe=universe,
                    )
                )
            except Exception as e:
                obs.gate = "error"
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
