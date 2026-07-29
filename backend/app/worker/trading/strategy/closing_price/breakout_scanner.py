"""돌파 추격 종목 스캐너 — 전고점 돌파 + 강한 종가 + 거래량 급증"""

import asyncio
from dataclasses import dataclass, field

import structlog

from app.domains.screener.filters.derivative_etf import DerivativeEtfFilter
from app.domains.stock.master_loader import load_stock_master
from app.external.kis.domestic_stock import KisDomesticStock

logger = structlog.get_logger()

# 실현변동성 산정 윈도우(일간 close-to-close 수익률 표본 수).
# counterfactual_daily.realized_vol 과 동일 정의(직전 20수익률 모표준편차).
_REALIZED_VOL_LOOKBACK = 20


def compute_realized_vol(closes_asc: list[float]) -> float:
    """과거→최신 종가 리스트의 직전 일간수익률(close-to-close) 모표준편차.

    counterfactual_daily.realized_vol 과 동일 정의(검증된 cf 기준과 일치).
    수익률 표본 2개 미만이면 0.0(게이트 무력 = 안전 폴백).
    """
    rets = [
        (closes_asc[k] - closes_asc[k - 1]) / closes_asc[k - 1]
        for k in range(1, len(closes_asc))
        if closes_asc[k - 1] > 0
    ]
    if len(rets) < 2:
        return 0.0
    mean = sum(rets) / len(rets)
    return (sum((r - mean) ** 2 for r in rets) / len(rets)) ** 0.5


@dataclass
class BreakoutCandidate:
    stock_code: str
    stock_name: str
    current_price: int
    prev_close: int
    today_high: int
    today_volume: int
    prev_volume: int
    volume_ratio: float  # 당일/전일 거래량 비율
    change_rate: float  # 당일 등락률
    high_20d: int  # 20일 최고가
    close_vs_high: float  # 종가/고가 비율
    trading_value: int
    score: float = 0.0
    detail: str = ""


@dataclass
class BreakoutRejected:
    stock_code: str
    stock_name: str
    reason: str
    detail: str = ""
    current_price: int | None = None


@dataclass
class BreakoutScanDiagnostics:
    total_checked: int = 0
    passed: int = 0
    rejected: list[BreakoutRejected] = field(default_factory=list)
    rejection_counts: dict[str, int] = field(default_factory=dict)


class BreakoutScanner:
    """돌파 추격 종목 스캔

    조건:
    1. 당일 등락률 ≥ +3% (상승 모멘텀)
    2. 거래량 ≥ 전일 × 1.5 (거래량 급증)
    3. 20일 신고가 돌파 (전고점 돌파)
    4. 종가 ≥ 고가 × 93% (강한 마감)
    5. 거래대금 ≥ 5억 (유동성)

    제외:
    - 등락률 +25% 이상 (과도한 급등)
    - 종가 < 고가 × 90% (약한 종가)
    """

    def __init__(self, config: dict | None = None) -> None:
        cfg = config or {}
        # 기본값 = 운영 튜닝값(seeds.py와 동기화). config 미지정 시 폴백.
        self._min_change_rate: float = cfg.get("min_change_rate", 0.03)
        self._max_change_rate: float = cfg.get("max_change_rate", 0.25)
        self._volume_ratio_min: float = cfg.get("volume_ratio_min", 1.5)
        # 종가/고가 0.93→0.95: 14일 분석에서 ≥0.95 갭업 승률 80%(베이스 50%).
        self._close_vs_high_min: float = cfg.get("close_vs_high_min", 0.95)
        self._close_vs_high_exclude: float = cfg.get("close_vs_high_exclude", 0.90)
        self._high_lookback: int = cfg.get("high_lookback", 20)
        # 신고가 강도 가산점 — 더 긴 기간 신고가도 함께 돌파하면 통계적으로 익일 갭상승 확률 상승.
        # 0이면 비활성. 동시 돌파 시 +10점, 둘 다 돌파 시 +20점 (max 100 cap에서 차감 없이 보너스).
        self._high_lookback_strong: int = int(cfg.get("high_lookback_strong", 60))
        self._high_lookback_strongest: int = int(cfg.get("high_lookback_strongest", 120))
        # 거래대금 5억→500억: 14일 분석 winner 평균 6,257억 vs loser 1,072억.
        self._min_trading_value: int = cfg.get("min_trading_value", 50_000_000_000)
        # 진입 직전 실현변동성(직전 20일 close-to-close 수익률 stdev) 상한. None=비활성(현행).
        # cf+라이브 교차검증(2026-06-16): 고변동 돌파는 익일 갭다운 경향(corr -0.313),
        # cf vol≤0.05 에서 net -0.417→-0.171%·승 34→38%. forward 검증용.
        self._max_realized_vol: float | None = cfg.get("max_realized_vol", None)
        self._max_candidates: int = cfg.get("max_candidates", 10)
        self._scan_universe_limit: int = cfg.get("scan_universe_limit", 120)
        self._derivative_filter = DerivativeEtfFilter()

    async def scan(self, kis_stock: KisDomesticStock) -> list[BreakoutCandidate]:
        """돌파 추격 후보 스캔 (기존 호환용)."""
        candidates, _ = await self.scan_with_diagnostics(kis_stock)
        return candidates

    async def scan_with_diagnostics(
        self, kis_stock: KisDomesticStock
    ) -> tuple[list[BreakoutCandidate], BreakoutScanDiagnostics]:
        """돌파 추격 후보 스캔 + 탈락 사유 집계."""
        logger.info(
            "돌파 추격 스캔 시작",
            strategy="breakout",
            scan_universe_limit=self._scan_universe_limit,
        )

        # 스캔 유니버스: 당일 등락률 상위 + 거래량 순위 상위 (시장 주도주 우선)
        # 이전: KOSPI 코드순 상위 60개 → 주도주 누락 문제
        universe: list[dict] = []
        derivative_excluded = 0
        try:
            rank_items: list = []
            try:
                rank_items.extend(await kis_stock.get_change_rank(is_upper=True))
            except Exception as e:
                logger.warning("등락률 순위 조회 실패", error=str(e), strategy="breakout")
            try:
                vol_rank = await kis_stock.get_volume_rank()
                seen = {r.stock_code for r in rank_items}
                rank_items.extend(r for r in vol_rank if r.stock_code not in seen)
            except Exception as e:
                logger.warning("거래량 순위 조회 실패", error=str(e), strategy="breakout")
            # 파생ETF·인버스·레버리지·ETN 제외 — 계좌가 파생ETF 미신청이면 주문이 거부된다.
            filtered_items = [r for r in rank_items if self._derivative_filter.passes(r)]
            derivative_excluded = len(rank_items) - len(filtered_items)
            universe = [{"code": r.stock_code, "name": r.stock_name or r.stock_code} for r in filtered_items]
            universe = universe[: self._scan_universe_limit]
            if universe:
                logger.info(
                    "돌파 추격 스캔 유니버스 (등락률+거래량 rank)",
                    strategy="breakout",
                    universe_size=len(universe),
                )
        except Exception as e:
            logger.warning("Rank 조회 실패, 마스터 fallback", strategy="breakout", error=str(e))

        # fallback: rank 실패 시 KOSPI 마스터
        if not universe:
            try:
                all_stocks = await load_stock_master()
                kospi_stocks = sorted(
                    [s for s in all_stocks if s["market"] == "kospi"],
                    key=lambda x: x["code"],
                )
                universe = kospi_stocks[: self._scan_universe_limit]
                logger.info(
                    "돌파 추격 스캔 유니버스 (마스터 fallback)",
                    strategy="breakout",
                    total_kospi=len(kospi_stocks),
                    universe_size=len(universe),
                )
            except Exception as e:
                logger.error("마스터 fallback 실패", strategy="breakout", error=str(e))

        if not universe:
            return [], BreakoutScanDiagnostics(total_checked=0, passed=0)

        candidates: list[BreakoutCandidate] = []
        diagnostics = BreakoutScanDiagnostics(total_checked=len(universe))
        if derivative_excluded:
            diagnostics.rejection_counts["derivative_etf"] = derivative_excluded

        for idx, item in enumerate(universe):
            stock_code = item["code"]
            stock_name = item.get("name") or stock_code
            if idx > 0:
                await asyncio.sleep(0.5)
            try:
                candidate, rejected = await self._evaluate(kis_stock, stock_code, stock_name)
                if candidate:
                    candidates.append(candidate)
                elif rejected:
                    diagnostics.rejected.append(rejected)
                    diagnostics.rejection_counts[rejected.reason] = (
                        diagnostics.rejection_counts.get(rejected.reason, 0) + 1
                    )
            except Exception as e:
                logger.debug("돌파 추격 개별 평가 실패", stock_code=stock_code, error=str(e))
                diagnostics.rejected.append(
                    BreakoutRejected(
                        stock_code=stock_code,
                        stock_name=stock_name,
                        reason="evaluation_error",
                        detail=str(e)[:200],
                    )
                )
                diagnostics.rejection_counts["evaluation_error"] = (
                    diagnostics.rejection_counts.get("evaluation_error", 0) + 1
                )

        candidates.sort(key=lambda c: c.score, reverse=True)
        result = candidates[: self._max_candidates]
        diagnostics.passed = len(result)
        logger.info(
            "돌파 추격 스캔 완료",
            total_checked=len(universe),
            passed=len(result),
            strategy="breakout",
            rejection_counts=diagnostics.rejection_counts,
        )
        return result, diagnostics

    async def _evaluate(
        self,
        kis_stock: KisDomesticStock,
        stock_code: str,
        stock_name: str,
    ) -> tuple[BreakoutCandidate | None, BreakoutRejected | None]:
        """단일 종목 평가"""
        daily_prices = await kis_stock.get_daily_price(stock_code, period="D")
        if not daily_prices or len(daily_prices) < self._high_lookback + 1:
            return None, BreakoutRejected(
                stock_code=stock_code,
                stock_name=stock_name,
                reason="insufficient_daily_history",
                detail=f"need={self._high_lookback + 1} got={len(daily_prices) if daily_prices else 0}",
            )

        price_data = await kis_stock.get_price(stock_code)
        current_price = price_data.current_price
        today_high = price_data.high_price
        today_volume = price_data.volume
        trading_value = price_data.trading_value

        if current_price <= 0 or today_high <= 0:
            return None, BreakoutRejected(
                stock_code=stock_code,
                stock_name=stock_name,
                reason="invalid_price_data",
                detail=f"current={current_price} high={today_high}",
            )

        # 일봉은 최신→과거 순서. 0번은 당일일 수 있으므로 전일은 1번 사용.
        prev = daily_prices[1]
        prev_close = prev.close_price
        prev_volume = prev.volume

        if prev_close <= 0 or prev_volume <= 0:
            return None, BreakoutRejected(
                stock_code=stock_code,
                stock_name=stock_name,
                reason="invalid_prev_day_data",
                detail=f"prev_close={prev_close} prev_volume={prev_volume}",
                current_price=current_price,
            )

        # === 필터 ===

        # 1. 거래대금 ≥ 5억
        if trading_value < self._min_trading_value:
            return None, BreakoutRejected(
                stock_code=stock_code,
                stock_name=stock_name,
                reason="low_trading_value",
                detail=f"{trading_value} < {self._min_trading_value}",
                current_price=current_price,
            )

        # 2. 등락률 체크
        change_rate = (current_price - prev_close) / prev_close
        if change_rate < self._min_change_rate:
            return None, BreakoutRejected(
                stock_code=stock_code,
                stock_name=stock_name,
                reason="change_rate_too_low",
                detail=f"change={change_rate:.4f} < {self._min_change_rate:.4f}",
                current_price=current_price,
            )
        if change_rate >= self._max_change_rate:
            return None, BreakoutRejected(
                stock_code=stock_code,
                stock_name=stock_name,
                reason="change_rate_too_high",
                detail=f"change={change_rate:.4f} >= {self._max_change_rate:.4f}",
                current_price=current_price,
            )

        # 3. 거래량 급증 (전일 대비 2배 이상)
        volume_ratio = today_volume / prev_volume if prev_volume > 0 else 0
        if volume_ratio < self._volume_ratio_min:
            return None, BreakoutRejected(
                stock_code=stock_code,
                stock_name=stock_name,
                reason="volume_ratio_too_low",
                detail=f"volume_ratio={volume_ratio:.3f} < {self._volume_ratio_min:.3f}",
                current_price=current_price,
            )

        # 4. 20일 신고가 돌파
        # 오늘 고가는 별도로 비교하므로 과거 20일 최고가는 오늘 봉을 제외하고 계산.
        high_20d = max(p.high_price for p in daily_prices[1 : self._high_lookback + 1])
        if today_high < high_20d:
            return None, BreakoutRejected(
                stock_code=stock_code,
                stock_name=stock_name,
                reason="no_breakout",
                detail=f"today_high={today_high} < high_{self._high_lookback}d={high_20d}",
                current_price=current_price,
            )

        # 5. 종가가 고가의 95% 이상 (강한 마감)
        close_vs_high = current_price / today_high if today_high > 0 else 0
        if close_vs_high < self._close_vs_high_min:
            return None, BreakoutRejected(
                stock_code=stock_code,
                stock_name=stock_name,
                reason="weak_close",
                detail=f"close_vs_high={close_vs_high:.4f} < {self._close_vs_high_min:.4f}",
                current_price=current_price,
            )

        # 제외: 약한 종가 (90% 미만)
        if close_vs_high < self._close_vs_high_exclude:
            return None, BreakoutRejected(
                stock_code=stock_code,
                stock_name=stock_name,
                reason="weak_close_excluded",
                detail=f"close_vs_high={close_vs_high:.4f} < {self._close_vs_high_exclude:.4f}",
                current_price=current_price,
            )

        # 6. 진입 직전 실현변동성 상한 (고변동 돌파 = 익일 갭다운 경향)
        # 당일 종가=current_price + 직전 20일 종가로 cf 와 동일하게 산정.
        if self._max_realized_vol is not None:
            prior_closes = [p.close_price for p in daily_prices[1 : _REALIZED_VOL_LOOKBACK + 1]]
            closes_asc = list(reversed(prior_closes)) + [current_price]
            realized_vol = compute_realized_vol(closes_asc)
            if realized_vol > self._max_realized_vol:
                return None, BreakoutRejected(
                    stock_code=stock_code,
                    stock_name=stock_name,
                    reason="realized_vol_too_high",
                    detail=f"realized_vol={realized_vol:.4f} > {self._max_realized_vol:.4f}",
                    current_price=current_price,
                )

        # === 점수 ===
        # 등락률 기여 (3%→0, 15%→40)
        change_score = min(40, (change_rate - self._min_change_rate) / 0.12 * 40)
        # 거래량 급증 (2배→0, 5배→30)
        vol_score = min(30, (volume_ratio - self._volume_ratio_min) / 3.0 * 30)
        # 종가 강도 (95%→0, 100%→30)
        close_score = (close_vs_high - self._close_vs_high_min) / 0.05 * 30

        # 신고가 강도 보너스 — 60일/120일 신고가 동시 돌파는 통계적으로 익일 갭 확률↑.
        # 데이터가 부족하면(lookback < daily_prices 길이) 보너스 없음.
        breakout_strength = ""
        bonus = 0.0
        if self._high_lookback_strong > 0 and len(daily_prices) > self._high_lookback_strong:
            high_strong = max(p.high_price for p in daily_prices[1 : self._high_lookback_strong + 1])
            if today_high >= high_strong:
                bonus += 10.0
                breakout_strength = f" {self._high_lookback_strong}일신고가↑"
        if self._high_lookback_strongest > 0 and len(daily_prices) > self._high_lookback_strongest:
            high_strongest = max(p.high_price for p in daily_prices[1 : self._high_lookback_strongest + 1])
            if today_high >= high_strongest:
                bonus += 10.0
                breakout_strength += f" {self._high_lookback_strongest}일신고가↑"

        score = change_score + vol_score + close_score + bonus

        detail = (
            f"등락률={change_rate:+.1%} 거래량비={volume_ratio:.1f}배 "
            f"{self._high_lookback}일고가={high_20d:,} 종가/고가={close_vs_high:.1%} "
            f"거래대금={trading_value / 1e8:.1f}억{breakout_strength}"
        )

        return (
            BreakoutCandidate(
                stock_code=stock_code,
                stock_name=stock_name,
                current_price=current_price,
                prev_close=prev_close,
                today_high=today_high,
                today_volume=today_volume,
                prev_volume=prev_volume,
                volume_ratio=volume_ratio,
                change_rate=change_rate,
                high_20d=high_20d,
                close_vs_high=close_vs_high,
                trading_value=trading_value,
                score=score,
                detail=detail,
            ),
            None,
        )
