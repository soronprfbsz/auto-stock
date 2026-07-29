"""종가 눌림목 반등 종목 스캐너 — 장중 급등 후 눌림 패턴 포착"""

from dataclasses import dataclass, field

import structlog

from app.domains.screener.filters.derivative_etf import DerivativeEtfFilter
from app.domains.stock.master_loader import load_stock_master
from app.external.kis.domestic_stock import KisDomesticStock

logger = structlog.get_logger()


@dataclass
class PullbackCandidate:
    stock_code: str
    stock_name: str
    current_price: int
    prev_close: int
    today_high: int
    high_change_pct: float  # 장중 고가/전일종가 변동률
    pullback_pct: float  # 고점 대비 눌림 비율
    trading_value: int  # 거래대금
    ma5: float  # 5일 이동평균
    ma20: float  # 20일 이동평균
    score: float = 0.0
    detail: str = ""


@dataclass
class PullbackRejected:
    stock_code: str
    stock_name: str
    reason: str
    detail: str = ""
    current_price: int | None = None


@dataclass
class PullbackScanDiagnostics:
    total_checked: int = 0
    passed: int = 0
    rejected: list[PullbackRejected] = field(default_factory=list)
    rejection_counts: dict[str, int] = field(default_factory=dict)


class PullbackScanner:
    """종가 눌림목 반등 종목 스캔

    조건:
    1. 장중 고가 ≥ 전일종가 +10% (급등 이력)
    2. 종가가 고점 대비 -5%~-10% 구간 (눌림 구간)
    3. 거래대금 ≥ 1000억 (유동성)
    4. 종가 > 20일 이동평균선 (추세 유지)
    5. 종가 > 5일 이동평균선 (단기 추세)

    제외:
    - 고점 대비 하락폭 > -10%
    - 최근 5일 중 4봉 이상 음봉
    """

    def __init__(self, config: dict | None = None) -> None:
        cfg = config or {}
        # 기본값 = 운영 튜닝값(seeds.py와 동기화). config 미지정 시 폴백.
        self._high_change_min: float = cfg.get("high_change_min", 0.07)
        # high_change_max: 너무 큰 급등 후 눌림은 평균회귀 실패율 높음 (14일 분석, 2026-05-26 0.20→0.18).
        self._high_change_max: float = cfg.get("high_change_max", 0.18)
        self._pullback_min: float = cfg.get("pullback_min", 0.05)
        self._pullback_max: float = cfg.get("pullback_max", 0.10)
        self._min_trading_value: int = cfg.get("min_trading_value", 50_000_000_000)
        self._ma_short: int = cfg.get("ma_short", 5)
        self._ma_long: int = cfg.get("ma_long", 20)
        self._max_bearish_candles: int = cfg.get("max_bearish_candles", 3)
        self._min_score: float = cfg.get("min_score", 50.0)
        self._max_candidates: int = cfg.get("max_candidates", 10)
        self._scan_universe_limit: int = cfg.get("scan_universe_limit", 120)
        self._derivative_filter = DerivativeEtfFilter()

    async def scan(self, kis_stock: KisDomesticStock) -> list[PullbackCandidate]:
        """눌림목 반등 후보 스캔 (기존 호환용)."""
        candidates, _ = await self.scan_with_diagnostics(kis_stock)
        return candidates

    async def scan_with_diagnostics(
        self, kis_stock: KisDomesticStock
    ) -> tuple[list[PullbackCandidate], PullbackScanDiagnostics]:
        """눌림목 반등 후보 스캔 + 탈락 사유 집계."""
        logger.info(
            "눌림목 반등 스캔 시작",
            strategy="pullback",
            scan_universe_limit=self._scan_universe_limit,
        )

        # 스캔 유니버스: 당일 등락률 상위 + 거래량 순위 상위 (시장 주도주 우선)
        # 이전: KOSPI 코드순 상위 60개 → 저유동성 종목 무더기 탈락 (low_trading_value 85%)
        universe: list[dict] = []
        derivative_excluded = 0
        try:
            rank_items: list = []
            try:
                rank_items.extend(await kis_stock.get_change_rank(is_upper=True))
            except Exception as e:
                logger.warning("등락률 순위 조회 실패", error=str(e), strategy="pullback")
            try:
                vol_rank = await kis_stock.get_volume_rank()
                seen = {r.stock_code for r in rank_items}
                rank_items.extend(r for r in vol_rank if r.stock_code not in seen)
            except Exception as e:
                logger.warning("거래량 순위 조회 실패", error=str(e), strategy="pullback")
            # 파생ETF·인버스·레버리지·ETN 제외 — 계좌가 파생ETF 미신청이면 주문이 거부된다.
            filtered_items = [r for r in rank_items if self._derivative_filter.passes(r)]
            derivative_excluded = len(rank_items) - len(filtered_items)
            universe = [{"code": r.stock_code, "name": r.stock_name or r.stock_code} for r in filtered_items]
            universe = universe[: self._scan_universe_limit]
            if universe:
                logger.info(
                    "눌림목 반등 스캔 유니버스 (등락률+거래량 rank)",
                    strategy="pullback",
                    universe_size=len(universe),
                )
        except Exception as e:
            logger.warning("Rank 조회 실패, 마스터 fallback", strategy="pullback", error=str(e))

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
                    "눌림목 반등 스캔 유니버스 (마스터 fallback)",
                    strategy="pullback",
                    total_kospi=len(kospi_stocks),
                    universe_size=len(universe),
                )
            except Exception as e:
                logger.error("마스터 fallback 실패", strategy="pullback", error=str(e))

        if not universe:
            return [], PullbackScanDiagnostics(total_checked=0, passed=0)

        candidates: list[PullbackCandidate] = []
        diagnostics = PullbackScanDiagnostics(total_checked=len(universe))
        if derivative_excluded:
            diagnostics.rejection_counts["derivative_etf"] = derivative_excluded

        for item in universe:
            stock_code = item["code"]
            stock_name = item.get("name") or stock_code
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
                logger.debug("눌림목 개별 평가 실패", stock_code=stock_code, error=str(e))
                diagnostics.rejected.append(
                    PullbackRejected(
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
            "눌림목 반등 스캔 완료",
            total_checked=len(universe),
            passed=len(result),
            strategy="pullback",
            rejection_counts=diagnostics.rejection_counts,
        )
        return result, diagnostics

    async def _evaluate(
        self,
        kis_stock: KisDomesticStock,
        stock_code: str,
        stock_name: str,
    ) -> tuple[PullbackCandidate | None, PullbackRejected | None]:
        """단일 종목 눌림목 평가"""
        daily_prices = await kis_stock.get_daily_price(stock_code, period="D")
        if not daily_prices or len(daily_prices) < self._ma_long + 1:
            return None, PullbackRejected(
                stock_code=stock_code,
                stock_name=stock_name,
                reason="insufficient_daily_history",
                detail=f"need={self._ma_long + 1} got={len(daily_prices) if daily_prices else 0}",
            )

        price_data = await kis_stock.get_price(stock_code)
        current_price = price_data.current_price
        today_high = price_data.high_price
        trading_value = price_data.trading_value

        if current_price <= 0 or today_high <= 0:
            return None, PullbackRejected(
                stock_code=stock_code,
                stock_name=stock_name,
                reason="invalid_price_data",
                detail=f"current={current_price} high={today_high}",
            )

        # 전일 종가 (일봉 0번은 당일일 수 있으므로 1번 사용)
        prev = daily_prices[1]
        prev_close = prev.close_price
        if prev_close <= 0:
            return None, PullbackRejected(
                stock_code=stock_code,
                stock_name=stock_name,
                reason="invalid_prev_close",
                detail=f"prev_close={prev_close}",
                current_price=current_price,
            )

        # === 필터 ===

        # 1. 거래대금 ≥ 1000억
        if trading_value < self._min_trading_value:
            return None, PullbackRejected(
                stock_code=stock_code,
                stock_name=stock_name,
                reason="low_trading_value",
                detail=f"{trading_value} < {self._min_trading_value}",
                current_price=current_price,
            )

        # 2. 장중 고가 ≥ 전일종가 +10%
        high_change_pct = (today_high - prev_close) / prev_close
        if high_change_pct < self._high_change_min:
            return None, PullbackRejected(
                stock_code=stock_code,
                stock_name=stock_name,
                reason="insufficient_high_change",
                detail=f"high_change={high_change_pct:.4f} < {self._high_change_min:.4f}",
                current_price=current_price,
            )
        if high_change_pct > self._high_change_max:
            return None, PullbackRejected(
                stock_code=stock_code,
                stock_name=stock_name,
                reason="excessive_high_change",
                detail=f"high_change={high_change_pct:.4f} > {self._high_change_max:.4f}",
                current_price=current_price,
            )

        # 3. 눌림 구간: 고점 대비 -5% ~ -10%
        pullback_pct = (today_high - current_price) / today_high
        if pullback_pct < self._pullback_min or pullback_pct > self._pullback_max:
            return None, PullbackRejected(
                stock_code=stock_code,
                stock_name=stock_name,
                reason="pullback_out_of_range",
                detail=f"pullback={pullback_pct:.4f} range=[{self._pullback_min:.4f},{self._pullback_max:.4f}]",
                current_price=current_price,
            )

        # 4. 20일 이동평균선 위
        closes_20 = [p.close_price for p in daily_prices[1 : self._ma_long + 1]]
        ma20 = sum(closes_20) / len(closes_20)
        if current_price <= ma20:
            return None, PullbackRejected(
                stock_code=stock_code,
                stock_name=stock_name,
                reason="below_ma20",
                detail=f"current={current_price} ma20={ma20:.1f}",
                current_price=current_price,
            )

        # 5. 5일 이동평균선 위
        closes_5 = [p.close_price for p in daily_prices[1 : self._ma_short + 1]]
        ma5 = sum(closes_5) / len(closes_5)
        if current_price <= ma5:
            return None, PullbackRejected(
                stock_code=stock_code,
                stock_name=stock_name,
                reason="below_ma5",
                detail=f"current={current_price} ma5={ma5:.1f}",
                current_price=current_price,
            )

        # === 제외 조건 ===

        # 최근 5일 중 음봉 개수
        bearish_count = 0
        for p in daily_prices[1:6]:
            if p.close_price < p.open_price:
                bearish_count += 1
        if bearish_count > self._max_bearish_candles:
            return None, PullbackRejected(
                stock_code=stock_code,
                stock_name=stock_name,
                reason="too_many_bearish_candles",
                detail=f"bearish_count={bearish_count} > {self._max_bearish_candles}",
                current_price=current_price,
            )

        # === 점수 계산 ===
        # 급등폭 (10%→0, 20%→30)
        high_score = min(30, (high_change_pct - self._high_change_min) / 0.10 * 30)
        # 눌림 적정성 (7.5% 부근이 최적, 5% 또는 10%에서 낮음)
        optimal_pullback = (self._pullback_min + self._pullback_max) / 2
        pullback_deviation = abs(pullback_pct - optimal_pullback)
        pullback_score = max(0, 30 - pullback_deviation / optimal_pullback * 30)
        # 거래대금 (1000억→0, 5000억→40)
        value_score = min(40, (trading_value / 1e11 - 1) / 4 * 40)

        score = high_score + pullback_score + value_score
        if score < self._min_score:
            return None, PullbackRejected(
                stock_code=stock_code,
                stock_name=stock_name,
                reason="score_below_min",
                detail=f"score={score:.2f} < min_score={self._min_score:.2f}",
                current_price=current_price,
            )

        detail = (
            f"고가변동={high_change_pct:+.1%} 눌림={pullback_pct:.1%} "
            f"MA5={ma5:,.0f} MA20={ma20:,.0f} 거래대금={trading_value / 1e8:.0f}억"
        )

        return (
            PullbackCandidate(
                stock_code=stock_code,
                stock_name=stock_name,
                current_price=current_price,
                prev_close=prev_close,
                today_high=today_high,
                high_change_pct=high_change_pct,
                pullback_pct=pullback_pct,
                trading_value=trading_value,
                ma5=ma5,
                ma20=ma20,
                score=score,
                detail=detail,
            ),
            None,
        )
