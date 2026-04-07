"""VWAP 눌림 재개 패턴 감지기

장중 한 차례 추세 고점을 형성한 종목이 VWAP 부근까지 눌린 뒤,
거래량 동반 재상승할 때 진입 시그널을 생성한다.
허용 시간: 13:00 ~ 14:20 (오후 보조 윈도우)
"""

from dataclasses import dataclass

from app.worker.trading.strategy.scalping.candle import Candle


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
        if stock_code in self._triggered:
            return None
        if not candles or len(candles) < 10 or intraday_vwap <= 0:
            return None

        # 1. 장중 한 차례 추세 고점 형성 확인
        highs = [c.high for c in candles]
        swing_high = max(highs)
        swing_high_idx = highs.index(swing_high)

        # 고점 이후 최소 3봉이 지나야 함 (눌림 확인)
        candles_after_high = len(candles) - 1 - swing_high_idx
        if candles_after_high < 3:
            return None

        # 2. 현재가가 VWAP 근처 (-0.3% ~ +0.3%)까지 눌렸다가 복귀
        vwap_upper = intraday_vwap * (1 + self._vwap_range_pct)

        # 고점 이후 캔들에서 VWAP 근처까지 눌린 적이 있는지
        post_high_candles = candles[swing_high_idx + 1:]
        pullback_lows = [c.low for c in post_high_candles]
        if not pullback_lows:
            return None
        pullback_low = min(pullback_lows)

        # 눌림이 VWAP 범위에 들어왔는지
        if pullback_low > vwap_upper:
            return None  # VWAP까지 내려오지 않음

        # 3. 눌림 구간 거래량 < 상승 구간의 50%
        rise_candles = candles[:swing_high_idx + 1]
        fall_candles = post_high_candles
        rise_vol = sum(c.volume for c in rise_candles) if rise_candles else 1
        fall_vol = sum(c.volume for c in fall_candles)
        if rise_vol > 0 and fall_vol / rise_vol > self._pullback_volume_ratio:
            return None

        # 4. 재상승: 현재가가 VWAP 위로 복귀
        if current_price <= intraday_vwap:
            return None

        # 5. 당일 저가 이탈 금지
        if current_price <= intraday_low:
            return None

        # 6. 최근 3봉 중 2개 이상 양봉
        recent = candles[-3:] if len(candles) >= 3 else candles
        up_count = sum(1 for c in recent if c.close > c.open)
        if up_count < self._min_up_candles:
            return None

        self._triggered.add(stock_code)

        detail = (
            f"VWAP눌림재개 고점={swing_high:,.0f} 눌림저점={pullback_low:,.0f} "
            f"현재={current_price:,.0f} VWAP={intraday_vwap:,.0f} "
            f"하락거래량비={fall_vol / rise_vol:.1%}"
        )
        return VwapPullbackSignal(
            stock_code=stock_code,
            swing_high=swing_high,
            pullback_low=pullback_low,
            recovery_price=current_price,
            vwap=intraday_vwap,
            detail=detail,
        )

    def reset_daily(self) -> None:
        self._triggered.clear()
