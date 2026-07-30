"""오프닝 레인지 돌파(ORB) 감지기

개장 후 첫 N개 1분봉(기본 5개)의 고가/저가로 오프닝 레인지를 정의하고,
현재가가 OR 고가를 상향 돌파하는 시점을 감지한다.
"""

from dataclasses import dataclass

from app.worker.trading.strategy._shared.candle import Candle


@dataclass
class OrbSignal:
    stock_code: str
    or_high: float
    or_low: float
    breakout_price: float
    or_avg_volume: float
    breakout_volume: float
    detail: str


class OrbDetector:
    """종목별 오프닝 레인지를 추적하고 돌파 시점을 감지한다."""

    def __init__(
        self,
        orb_candle_count: int = 5,
        orb_volume_ratio: float = 1.5,
        min_or_width_pct: float = 0.0,
    ) -> None:
        self._orb_candle_count = orb_candle_count
        self._volume_ratio = orb_volume_ratio
        # OR 폭이 OR 중앙가 대비 이 비율 미만이면 "너무 좁은 OR"로 판단,
        # 가짜 돌파 위험이 높다고 보고 당일 ORB 진입을 차단한다.
        # 0이면 비활성, 0.005=0.5% 등.
        self._min_or_width_pct = max(0.0, float(min_or_width_pct))
        # 종목별 상태
        self._or_ranges: dict[str, tuple[float, float, float]] = {}  # stock → (high, low, avg_vol)
        self._triggered: set[str] = set()  # 당일 돌파 발생한 종목 (중복 방지)
        self._narrow_or: set[str] = set()  # OR 폭 부족으로 당일 차단된 종목

    def try_set_range(self, stock_code: str, candles: list[Candle]) -> bool:
        """첫 N개 캔들이 모이면 OR을 확정한다. 이미 설정됐으면 False.

        candles 는 과거→최신 오름차순이어야 한다 — OR은 개장 첫 N봉이므로
        뒤(최근)가 아니라 앞에서 잘라낸다.

        OR 폭이 너무 좁으면(min_or_width_pct 미만) 등록을 거부하고
        당일 narrow_or 차단 목록에 등록한다 — 가짜 돌파 회피.
        """
        if stock_code in self._or_ranges:
            return False
        if len(candles) < self._orb_candle_count:
            return False

        or_candles = candles[: self._orb_candle_count]
        or_high = max(c.high for c in or_candles)
        or_low = min(c.low for c in or_candles)
        or_avg_volume = sum(c.volume for c in or_candles) / self._orb_candle_count

        # OR 폭 비율 검증
        if self._min_or_width_pct > 0:
            or_mid = (or_high + or_low) / 2 if or_high > 0 and or_low > 0 else 0
            if or_mid > 0:
                width_pct = (or_high - or_low) / or_mid
                if width_pct < self._min_or_width_pct:
                    self._narrow_or.add(stock_code)
                    return False

        self._or_ranges[stock_code] = (or_high, or_low, or_avg_volume)
        return True

    def is_narrow_or(self, stock_code: str) -> bool:
        return stock_code in self._narrow_or

    def has_range(self, stock_code: str) -> bool:
        return stock_code in self._or_ranges

    def get_range(self, stock_code: str) -> tuple[float, float, float] | None:
        """(or_high, or_low, or_avg_volume) 반환."""
        return self._or_ranges.get(stock_code)

    def check_breakout(
        self,
        stock_code: str,
        current_price: float,
        current_volume: float,
        intraday_vwap: float,
        recent_up_candles: int,
        intraday_high: float,
        *,
        max_pullback_pct: float = 0.04,
        min_up_candles: int = 2,
    ) -> OrbSignal | None:
        """ORB 돌파 조건을 모두 체크하고, 충족 시 OrbSignal을 반환한다."""
        signal, _ = self.check_breakout_with_reason(
            stock_code,
            current_price,
            current_volume,
            intraday_vwap,
            recent_up_candles,
            intraday_high,
            max_pullback_pct=max_pullback_pct,
            min_up_candles=min_up_candles,
        )
        return signal

    def check_breakout_with_reason(
        self,
        stock_code: str,
        current_price: float,
        current_volume: float,
        intraday_vwap: float,
        recent_up_candles: int,
        intraday_high: float,
        *,
        max_pullback_pct: float = 0.04,
        min_up_candles: int = 2,
    ) -> tuple[OrbSignal | None, str | None]:
        """ORB 돌파 체크 + 차단 사유 반환. (signal, reason) 튜플."""
        if stock_code in self._triggered:
            return None, "orb_already_triggered"
        if stock_code in self._narrow_or:
            return None, "narrow_or"

        rng = self._or_ranges.get(stock_code)
        if rng is None:
            return None, "no_or_range"

        or_high, or_low, or_avg_volume = rng

        if current_price <= or_high:
            gap = (or_high - current_price) / or_high * 100 if or_high > 0 else 0
            return None, f"below_or_high(price={int(current_price)}<={int(or_high)} -{gap:.2f}%)"

        if or_avg_volume > 0 and current_volume < or_avg_volume * self._volume_ratio:
            return None, (
                f"volume_low(vol={int(current_volume)}<min={int(or_avg_volume * self._volume_ratio)} "
                f"={self._volume_ratio:.1f}×OR_avg)"
            )

        if intraday_vwap > 0 and current_price <= intraday_vwap:
            return None, f"below_vwap(price={int(current_price)}<=vwap={int(intraday_vwap)})"

        if recent_up_candles < min_up_candles:
            return None, f"not_enough_up_candles({recent_up_candles}<{min_up_candles})"

        if intraday_high > 0:
            pullback = (intraday_high - current_price) / intraday_high
            if pullback > max_pullback_pct:
                return None, f"pullback_deep({pullback * 100:.2f}%>{max_pullback_pct * 100:.2f}%)"

        self._triggered.add(stock_code)

        detail = (
            f"ORB돌파 OR고가={or_high:,.0f} 현재가={current_price:,.0f} "
            f"거래량={current_volume:,.0f}(OR평균×{current_volume / or_avg_volume:.1f}) "
            f"VWAP={intraday_vwap:,.0f}"
        )
        return (
            OrbSignal(
                stock_code=stock_code,
                or_high=or_high,
                or_low=or_low,
                breakout_price=current_price,
                or_avg_volume=or_avg_volume,
                breakout_volume=current_volume,
                detail=detail,
            ),
            None,
        )

    def release(self, stock_code: str) -> None:
        """당일 돌파 등록을 되돌린다 — 신호가 진입으로 이어지지 않았을 때.

        `_triggered` 는 신호 반환 시점에 등록되므로, 이후 AI 차단·품질 필터·
        가용자금 부족·주문 실패로 막히면 진입 없이 "당일 1회"가 타버린다
        (2026-07-30: 진입 없이 소진된 종목-일이 vwap 80건·orb 4건).
        엔진이 그 경로에서 이 메서드로 소진을 취소한다.
        """
        self._triggered.discard(stock_code)

    def reset_daily(self) -> None:
        """장 시작 시 호출 — 전일 상태 초기화."""
        self._or_ranges.clear()
        self._triggered.clear()
        self._narrow_or.clear()

    def remove_stock(self, stock_code: str) -> None:
        """구독 종목 제거 시 상태 정리."""
        self._or_ranges.pop(stock_code, None)
        self._triggered.discard(stock_code)
        self._narrow_or.discard(stock_code)
