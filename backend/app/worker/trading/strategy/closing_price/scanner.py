"""종가베팅 종목 스캐너 — 단테 Core 전략 조건 필터"""

import asyncio
import math
from dataclasses import dataclass, field

import structlog

from app.domains.screener.filters.derivative_etf import DerivativeEtfFilter
from app.domains.stock.master_loader import load_stock_master
from app.external.kis.domestic_stock import KisDomesticStock
from app.worker.trading.strategy.closing_price.breakout_scanner import (
    _REALIZED_VOL_LOOKBACK,
    compute_realized_vol,
)

logger = structlog.get_logger()


@dataclass
class ClosingPriceCandidate:
    stock_code: str
    stock_name: str
    current_price: int
    prev_close: int
    today_high: int
    today_volume: int
    prev_volume: int
    volume_ratio: float  # 당일/전일 거래량 비율
    high_change_pct: float  # 당일고가/전일종가 변동률
    ma120: float  # 120일 이평선
    bb_lower: float  # 볼린저 하단
    trading_value: int  # 거래대금
    score: float = 0.0  # 종합 점수
    detail: str = ""
    # 진입 계측(2026-06-18) — 게이트 아님, candidate context 기록용(변동성/이격 ↔ 손익 분석).
    bb_proximity: float = 0.0  # 볼린저 하단 근접도(0~1). current>ma20=bb_middle 구조상 통상 0.
    realized_vol: float = 0.0  # 진입직전 20일 close-to-close 수익률 모표준편차.
    ma_gap_pct: float = 0.0  # MA20 이격도(current/ma - 1).


@dataclass
class ClosingPriceRejected:
    stock_code: str
    stock_name: str
    reason: str
    detail: str = ""
    current_price: int | None = None


@dataclass
class ClosingPriceScanDiagnostics:
    total_checked: int = 0
    passed: int = 0
    rejected: list[ClosingPriceRejected] = field(default_factory=list)
    rejection_counts: dict[str, int] = field(default_factory=dict)


class ClosingPriceScanner:
    """종가베팅 종목 스캔

    조건:
    1. 당일 거래량 ≤ 전일 50% (수급 소진 확인)
    2. 당일 고가 ≥ 전일종가 +12% (장중 급등 이력 — 약한 급등은 익일 갭 동력 부족)
    3. 현재가 > 120일 이평선 (대세 상승 추세)
    4. 볼린저 하단 근접 (눌림목)
    5. 거래대금 ≥ 5억 (유동성)
    """

    def __init__(self, config: dict | None = None) -> None:
        cfg = config or {}
        # 기본값 = 운영 튜닝값(seeds.py와 동기화). config 미지정 시 폴백.
        self._volume_ratio_max: float = cfg.get("volume_ratio_max", 1.0)
        self._high_change_min: float = cfg.get("high_change_min", 0.12)
        # ma_period 60→20: KIS 일봉 1회 30개 반환 한계 우회 + 단타 맥락 20일 MA 유의.
        self._ma_period: int = cfg.get("ma_period", 20)
        # 거래대금 5억→300억: 14일 분석에서 ≥300억 갭업 승률 80%(베이스 58.8%).
        self._min_trading_value: int = cfg.get("min_trading_value", 30_000_000_000)
        self._bb_period: int = cfg.get("bb_period", 20)
        self._bb_num_std: float = cfg.get("bb_num_std", 2.0)
        self._max_candidates: int = cfg.get("max_candidates", 10)
        self._scan_universe_limit: int = cfg.get("scan_universe_limit", 120)
        # 순위 API는 파생ETF·인버스·레버리지·ETN을 안 걸러 종가베팅 후보로 유입된다
        # (2026-06-18 분석: ETF 진입 2건 0승, 개별주 갭 엣지 부재). universe 단계에서 제외.
        self._derivative_filter = DerivativeEtfFilter()

    async def scan(self, kis_stock: KisDomesticStock) -> list[ClosingPriceCandidate]:
        """종가베팅 후보 스캔 (기존 호환용)."""
        candidates, _ = await self.scan_with_diagnostics(kis_stock)
        return candidates

    async def scan_with_diagnostics(
        self, kis_stock: KisDomesticStock
    ) -> tuple[list[ClosingPriceCandidate], ClosingPriceScanDiagnostics]:
        """종가베팅 후보 스캔 + 탈락 사유 집계."""
        logger.info(
            "종가베팅 스캔 시작",
            strategy="closing_price",
            scan_universe_limit=self._scan_universe_limit,
        )

        # 스캔 유니버스: 당일 등락률 상위 + 거래량 순위 상위 (마하세븐 "시장 주도주")
        # 이전: KOSPI 코드순 상위 60개 → 우선주/오래된 지주회사만 스캔되어 실제 주도주 누락
        # 이후: 당일 rank API 우선. 실패 시 KOSPI 마스터로 fallback.
        universe: list[dict] = []
        derivative_excluded = 0
        try:
            rank_items: list = []
            try:
                rank_items.extend(await kis_stock.get_change_rank(is_upper=True))
            except Exception as e:
                logger.warning("등락률 순위 조회 실패", error=str(e), strategy="closing_price")
            try:
                vol_rank = await kis_stock.get_volume_rank()
                seen = {r.stock_code for r in rank_items}
                rank_items.extend(r for r in vol_rank if r.stock_code not in seen)
            except Exception as e:
                logger.error("거래량 순위 조회 실패", error=str(e), strategy="closing_price")
            # 파생ETF·인버스·레버리지·ETN 제외 (매매 불가/종가베팅 universe 부적합).
            filtered_items = [r for r in rank_items if self._derivative_filter.passes(r)]
            derivative_excluded = len(rank_items) - len(filtered_items)
            universe = [{"code": r.stock_code, "name": r.stock_name or r.stock_code} for r in filtered_items]
            universe = universe[: self._scan_universe_limit]
            if universe:
                logger.info(
                    "종가베팅 스캔 유니버스 (등락률+거래량 rank)",
                    strategy="closing_price",
                    universe_size=len(universe),
                )
        except Exception as e:
            logger.warning("Rank 조회 실패, 마스터 fallback", strategy="closing_price", error=str(e))

        # fallback: rank 실패 시 KOSPI 마스터 코드순
        if not universe:
            try:
                all_stocks = await load_stock_master()
                kospi_stocks = sorted(
                    [s for s in all_stocks if s["market"] == "kospi"],
                    key=lambda x: x["code"],
                )
                universe = kospi_stocks[: self._scan_universe_limit]
                logger.info(
                    "종가베팅 스캔 유니버스 (마스터 fallback)",
                    strategy="closing_price",
                    total_kospi=len(kospi_stocks),
                    universe_size=len(universe),
                )
            except Exception as e:
                logger.error("마스터 fallback 실패", strategy="closing_price", error=str(e))

        if not universe:
            return [], ClosingPriceScanDiagnostics(total_checked=0, passed=0)

        candidates: list[ClosingPriceCandidate] = []
        diagnostics = ClosingPriceScanDiagnostics(total_checked=len(universe))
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
                logger.debug("종가베팅 개별 평가 실패", stock_code=stock_code, error=str(e))
                diagnostics.rejected.append(
                    ClosingPriceRejected(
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
            "종가베팅 스캔 완료",
            total_checked=len(universe),
            passed=len(result),
            strategy="closing_price",
            rejection_counts=diagnostics.rejection_counts,
        )
        return result, diagnostics

    async def _evaluate(
        self,
        kis_stock: KisDomesticStock,
        stock_code: str,
        stock_name: str,
    ) -> tuple[ClosingPriceCandidate | None, ClosingPriceRejected | None]:
        """단일 종목 평가"""
        # 일봉 데이터 (120일선 계산에 최소 120개 필요)
        daily_prices = await kis_stock.get_daily_price(stock_code, period="D")
        if not daily_prices or len(daily_prices) < self._ma_period + 1:
            return None, ClosingPriceRejected(
                stock_code=stock_code,
                stock_name=stock_name,
                reason="insufficient_daily_history",
                detail=f"need={self._ma_period + 1} got={len(daily_prices) if daily_prices else 0}",
            )

        # 현재가 조회
        price_data = await kis_stock.get_price(stock_code)
        current_price = price_data.current_price
        today_high = price_data.high_price
        today_volume = price_data.volume
        trading_value = price_data.trading_value

        if current_price <= 0:
            return None, ClosingPriceRejected(
                stock_code=stock_code,
                stock_name=stock_name,
                reason="invalid_current_price",
                detail=f"current_price={current_price}",
            )

        # 일봉은 최신→과거 순서. 0번은 당일일 수 있으므로 전일은 1번 사용.
        prev = daily_prices[1]
        prev_close = prev.close_price
        prev_volume = prev.volume

        if prev_close <= 0 or prev_volume <= 0:
            return None, ClosingPriceRejected(
                stock_code=stock_code,
                stock_name=stock_name,
                reason="invalid_prev_day_data",
                detail=f"prev_close={prev_close} prev_volume={prev_volume}",
                current_price=current_price,
            )

        # === 필터 조건 ===

        # 1. 거래대금 ≥ 5억
        if trading_value < self._min_trading_value:
            return None, ClosingPriceRejected(
                stock_code=stock_code,
                stock_name=stock_name,
                reason="low_trading_value",
                detail=f"{trading_value} < {self._min_trading_value}",
                current_price=current_price,
            )

        # 2. 거래량 비율: 당일/전일 ≤ 50%
        volume_ratio = today_volume / prev_volume
        if volume_ratio > self._volume_ratio_max:
            return None, ClosingPriceRejected(
                stock_code=stock_code,
                stock_name=stock_name,
                reason="volume_not_dry",
                detail=f"volume_ratio={volume_ratio:.3f} > {self._volume_ratio_max:.3f}",
                current_price=current_price,
            )

        # 3. 당일 고가 ≥ 전일종가 +10%
        high_change_pct = (today_high - prev_close) / prev_close
        if high_change_pct < self._high_change_min:
            return None, ClosingPriceRejected(
                stock_code=stock_code,
                stock_name=stock_name,
                reason="insufficient_high_change",
                detail=f"high_change={high_change_pct:.4f} < {self._high_change_min:.4f}",
                current_price=current_price,
            )

        # 4. 120일 이평선 위
        closes = [p.close_price for p in daily_prices[1 : self._ma_period + 1]]
        ma120 = sum(closes) / len(closes)
        if current_price <= ma120:
            return None, ClosingPriceRejected(
                stock_code=stock_code,
                stock_name=stock_name,
                reason="below_ma",
                detail=f"current={current_price} ma={ma120:.1f}",
                current_price=current_price,
            )

        # 5. 볼린저 밴드 하단 근접 (20일 기준)
        bb_closes = [p.close_price for p in daily_prices[1 : self._bb_period + 1]]
        if len(bb_closes) < self._bb_period:
            return None, ClosingPriceRejected(
                stock_code=stock_code,
                stock_name=stock_name,
                reason="insufficient_bb_history",
                detail=f"need={self._bb_period} got={len(bb_closes)}",
                current_price=current_price,
            )
        bb_middle = sum(bb_closes) / self._bb_period
        bb_std = math.sqrt(sum((c - bb_middle) ** 2 for c in bb_closes) / self._bb_period)
        bb_lower = bb_middle - self._bb_num_std * bb_std

        # 볼린저 하단 근접도 (0~1, 하단에 가까울수록 높음)
        bb_width = (bb_middle - bb_lower) if bb_middle > bb_lower else 1
        bb_proximity = max(0, 1 - (current_price - bb_lower) / bb_width) if bb_width > 0 else 0

        # === 제외 조건 ===
        # 과도한 급등 (당일 변동률 +25% 이상)
        if high_change_pct >= 0.25:
            return None, ClosingPriceRejected(
                stock_code=stock_code,
                stock_name=stock_name,
                reason="excessive_spike",
                detail=f"high_change={high_change_pct:.4f} >= 0.2500",
                current_price=current_price,
            )

        # === 점수 계산 ===
        # 거래량 감소가 클수록 좋음 (0.5→50점, 0.1→90점)
        volume_score = max(0, (self._volume_ratio_max - volume_ratio) / self._volume_ratio_max * 40)
        # 급등폭이 클수록 좋음 (+10%→0점, +20%→30점)
        high_score = min(30, (high_change_pct - self._high_change_min) / 0.10 * 30)
        # 볼린저 하단 근접도
        bb_score = bb_proximity * 30

        score = volume_score + high_score + bb_score

        # === 진입 계측 (게이트 아님 — candidate context 기록용) ===
        # 진입직전 실현변동성: 직전 20일 close-to-close 모표준편차(breakout 과 동일 정의).
        closes_asc = [float(c) for c in reversed(closes[:_REALIZED_VOL_LOOKBACK])] + [float(current_price)]
        realized_vol = compute_realized_vol(closes_asc)
        # MA20 이격도(현재가/20MA - 1). current>ma 게이트 통과분이라 통상 양수.
        ma_gap_pct = (current_price / ma120 - 1) if ma120 > 0 else 0.0

        detail = (
            f"거래량비={volume_ratio:.1%} 고가변동={high_change_pct:+.1%} "
            f"MA120={ma120:,.0f} BB하단={bb_lower:,.0f} 거래대금={trading_value / 1e8:.1f}억"
        )

        return (
            ClosingPriceCandidate(
                stock_code=stock_code,
                stock_name=stock_name,
                current_price=current_price,
                prev_close=prev_close,
                today_high=today_high,
                today_volume=today_volume,
                prev_volume=prev_volume,
                volume_ratio=volume_ratio,
                high_change_pct=high_change_pct,
                ma120=ma120,
                bb_lower=bb_lower,
                trading_value=trading_value,
                score=score,
                detail=detail,
                bb_proximity=float(bb_proximity),
                realized_vol=realized_vol,
                ma_gap_pct=ma_gap_pct,
            ),
            None,
        )
