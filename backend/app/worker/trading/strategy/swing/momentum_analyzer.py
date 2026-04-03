"""가격/거래량 기반 모멘텀 스윙 분석기"""

from dataclasses import dataclass

import structlog

logger = structlog.get_logger()


@dataclass
class MomentumSignal:
    """모멘텀 시그널"""
    stock_code: str
    signal_type: str  # volume_surge | breakout | golden_cross
    strength: float   # 0.0 ~ 1.0
    detail: str


class MomentumAnalyzer:
    """일봉 기반 모멘텀 시그널 탐지

    candles: list[dict] 형태, 최신→과거 순서
    각 dict: {"open", "high", "low", "close", "volume"}
    """

    def __init__(
        self,
        volume_surge_ratio: float = 3.0,
        breakout_lookback_days: int = 20,
        golden_cross_fast: int = 5,
        golden_cross_slow: int = 20,
    ) -> None:
        self._volume_surge_ratio = volume_surge_ratio
        self._breakout_lookback = breakout_lookback_days
        self._gc_fast = golden_cross_fast
        self._gc_slow = golden_cross_slow

    def detect_signals(self, candles: list[dict], stock_code: str = "") -> list[MomentumSignal]:
        """일봉 리스트에서 모멘텀 시그널을 탐지한다."""
        signals: list[MomentumSignal] = []
        if len(candles) < 2:
            return signals

        latest = candles[0]

        vol_signal = self._check_volume_surge(candles, latest, stock_code)
        if vol_signal:
            signals.append(vol_signal)

        breakout_signal = self._check_breakout(candles, latest, stock_code)
        if breakout_signal:
            signals.append(breakout_signal)

        gc_signal = self._check_golden_cross(candles, latest, stock_code)
        if gc_signal:
            signals.append(gc_signal)

        return signals

    def _check_volume_surge(self, candles, latest, stock_code) -> MomentumSignal | None:
        lookback = min(20, len(candles) - 1)
        if lookback < 5:
            return None

        avg_vol = sum(c["volume"] for c in candles[1:lookback + 1]) / lookback
        if avg_vol <= 0:
            return None

        ratio = latest["volume"] / avg_vol
        is_bullish = latest["close"] >= latest["open"]

        if ratio >= self._volume_surge_ratio and is_bullish:
            return MomentumSignal(
                stock_code=stock_code,
                signal_type="volume_surge",
                strength=min(1.0, ratio / (self._volume_surge_ratio * 2)),
                detail=f"거래량 {ratio:.1f}배 (평균 대비)",
            )
        return None

    def _check_breakout(self, candles, latest, stock_code) -> MomentumSignal | None:
        lookback = min(self._breakout_lookback, len(candles) - 1)
        if lookback < 5:
            return None

        past_high = max(c["high"] for c in candles[1:lookback + 1])
        avg_vol = sum(c["volume"] for c in candles[1:lookback + 1]) / lookback

        if latest["close"] > past_high and avg_vol > 0 and latest["volume"] / avg_vol >= 2.0:
            pct = (latest["close"] - past_high) / past_high
            return MomentumSignal(
                stock_code=stock_code,
                signal_type="breakout",
                strength=min(1.0, pct * 10),
                detail=f"{lookback}일 고가 {past_high:,}원 돌파 ({pct:.1%})",
            )
        return None

    def _check_golden_cross(self, candles, latest, stock_code) -> MomentumSignal | None:
        if len(candles) < self._gc_slow + 2:
            return None

        closes = [c["close"] for c in candles]

        def ma(period, offset=0):
            return sum(closes[offset:offset + period]) / period

        fast_now = ma(self._gc_fast, 0)
        slow_now = ma(self._gc_slow, 0)

        # fast MA가 slow MA보다 위에 있어야 골든크로스 유효 상태
        if fast_now <= slow_now:
            return None

        # 골든크로스 탐지: 최근 fast_period 일 내 어느 시점에 fast MA가 slow MA를 상향 돌파했는지
        # 또는 fast MA와 slow MA의 gap이 최근 급격히 확대(모멘텀 가속)된 경우도 포함
        cross_found = False
        max_lookback = len(candles) - self._gc_slow
        for offset in range(1, max_lookback + 1):
            fast_prev = ma(self._gc_fast, offset)
            slow_prev = ma(self._gc_slow, offset)
            if fast_prev <= slow_prev:
                cross_found = True
                break

        if cross_found:
            avg_vol_recent = sum(c["volume"] for c in candles[:5]) / 5
            avg_vol_past = sum(c["volume"] for c in candles[5:15]) / max(1, min(10, len(candles) - 5))
            vol_increasing = avg_vol_recent > avg_vol_past

            if vol_increasing:
                return MomentumSignal(
                    stock_code=stock_code,
                    signal_type="golden_cross",
                    strength=0.7,
                    detail=f"{self._gc_fast}MA/{self._gc_slow}MA 골든크로스 + 거래량 증가",
                )
        return None
