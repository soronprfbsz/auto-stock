"""VWAP 눌림 재개 패턴 감지기

장중 한 차례 추세 고점을 형성한 종목이 VWAP 부근까지 눌린 뒤,
거래량 동반 재상승할 때 진입 시그널을 생성한다.

진입 허용 시간대는 이 detector 가 아니라 엔진의 trading_windows
(pullback_start ~ pullback_end) 가 제어한다 — 운영 기본값 10:30~14:30.
"""

from dataclasses import dataclass

from app.worker.trading.strategy._shared.candle import Candle


@dataclass
class VwapPullbackSignal:
    stock_code: str
    swing_high: float
    pullback_low: float
    recovery_price: float
    vwap: float
    detail: str


class VwapPullbackDetector:
    """종목별 VWAP 눌림 재개 패턴을 감지한다."""

    def __init__(self, config: dict | None = None) -> None:
        cfg = config or {}
        self._vwap_range_pct: float = cfg.get("vwap_range_pct", 0.003)
        self._pullback_volume_ratio: float = cfg.get("pullback_volume_ratio", 0.5)
        self._min_up_candles: int = cfg.get("min_recent_up_candles", 2)
        self._triggered: set[str] = set()

    def check(
        self,
        stock_code: str,
        candles: list[Candle],
        current_price: float,
        intraday_vwap: float,
        intraday_low: float,
    ) -> VwapPullbackSignal | None:
        """VWAP 눌림 재개 조건을 모두 체크한다."""
        signal, _ = self.check_with_reason(stock_code, candles, current_price, intraday_vwap, intraday_low)
        return signal

    def check_with_reason(
        self,
        stock_code: str,
        candles: list[Candle],
        current_price: float,
        intraday_vwap: float,
        intraday_low: float,
    ) -> tuple[VwapPullbackSignal | None, str | None]:
        """VWAP 눌림 재개 체크 + 차단 사유 반환. (signal, reason) 튜플."""
        if stock_code in self._triggered:
            return None, "vwap_already_triggered"
        if not candles:
            return None, "no_candles"
        if len(candles) < 10:
            return None, f"insufficient_candles({len(candles)}<10)"
        if intraday_vwap <= 0:
            return None, "no_vwap"

        highs = [c.high for c in candles]
        swing_high = max(highs)
        swing_high_idx = highs.index(swing_high)

        candles_after_high = len(candles) - 1 - swing_high_idx
        if candles_after_high < 3:
            return None, f"no_swing_formed(after_high={candles_after_high}<3)"

        vwap_upper = intraday_vwap * (1 + self._vwap_range_pct)
        post_high_candles = candles[swing_high_idx + 1 :]
        pullback_lows = [c.low for c in post_high_candles]
        if not pullback_lows:
            return None, "no_post_high_candles"
        pullback_low = min(pullback_lows)

        if pullback_low > vwap_upper:
            gap = (pullback_low - vwap_upper) / vwap_upper * 100 if vwap_upper > 0 else 0
            return None, f"pullback_above_vwap(low={int(pullback_low)}>vwap_upper={int(vwap_upper)} +{gap:.2f}%)"

        rise_candles = candles[: swing_high_idx + 1]
        fall_candles = post_high_candles
        rise_vol = sum(c.volume for c in rise_candles) if rise_candles else 1
        fall_vol = sum(c.volume for c in fall_candles)
        if rise_vol > 0 and fall_vol / rise_vol > self._pullback_volume_ratio:
            return None, (f"pullback_vol_high(fall/rise={fall_vol / rise_vol:.1%}>{self._pullback_volume_ratio:.0%})")

        if current_price <= intraday_vwap:
            return None, f"below_vwap(price={int(current_price)}<=vwap={int(intraday_vwap)})"

        if current_price <= intraday_low:
            return None, f"below_intraday_low(price={int(current_price)}<=low={int(intraday_low)})"

        recent = candles[-3:] if len(candles) >= 3 else candles
        up_count = sum(1 for c in recent if c.close > c.open)
        if up_count < self._min_up_candles:
            return None, f"not_enough_up_candles({up_count}<{self._min_up_candles})"

        self._triggered.add(stock_code)

        detail = (
            f"VWAP눌림재개 고점={swing_high:,.0f} 눌림저점={pullback_low:,.0f} "
            f"현재={current_price:,.0f} VWAP={intraday_vwap:,.0f} "
            f"하락거래량비={fall_vol / rise_vol:.1%}"
        )
        return (
            VwapPullbackSignal(
                stock_code=stock_code,
                swing_high=swing_high,
                pullback_low=pullback_low,
                recovery_price=current_price,
                vwap=intraday_vwap,
                detail=detail,
            ),
            None,
        )

    def release(self, stock_code: str) -> None:
        """당일 신호 등록을 되돌린다 — 신호가 진입으로 이어지지 않았을 때.

        `_triggered` 는 신호 반환 시점에 등록되므로, 엔진의 fallback 강화필터가
        신호를 버리거나 이후 AI/품질/자금/주문 단계에서 막히면 진입 없이
        "당일 1회"가 타버린다(2026-07-30: 83 종목-일 중 진입은 3건뿐).
        """
        self._triggered.discard(stock_code)

    def reset_daily(self) -> None:
        self._triggered.clear()
