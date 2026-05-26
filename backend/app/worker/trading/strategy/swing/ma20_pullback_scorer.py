"""MA20 눌림목 + 거래량 동반 반등 스코어 (주린맵 전략 — 백테스트 2026-05-26).

진입 조건 (백테스트 shadow_vpvr_strategies.entry_ma20_pullback 정확 재현):
  - |close - MA20| / MA20 <= 0.02
  - close > prev_close (전일 종가 대비 상승 = 반등)
  - volume >= vol_avg20 * 1.3
  - 260일 lookback 저점 +3% 이내가 아닐 것

캔들 순서: 최신 → 과거 (candles[0] = 오늘 종가 기준).
MA20·vol_avg20은 현재 봉 포함 SMA(20). 백테스트 IndicatorBundle과 일치.
"""

from dataclasses import dataclass, field

MA_PERIOD = 20
VOL_AVG_PERIOD = 20
MA60_PERIOD = 60
LOOKBACK_52W = 260

MA20_TOLERANCE = 0.02
VOL_RATIO_MIN = 1.3
NEAR_52W_LOW_FACTOR = 1.03


@dataclass
class Ma20PullbackScore:
    """MA20 눌림목 매수 신호 결과."""

    stock_code: str
    current_price: int
    prev_close: int

    ma20: float
    ma20_diff_pct: float  # (close - ma20) / ma20

    is_rebound: bool  # close > prev_close
    rebound_pct: float  # (close - prev_close) / prev_close

    volume: int
    volume_avg_20: float
    volume_ratio: float  # volume / volume_avg_20

    is_above_ma60: bool | None  # 60봉 이상이면 추세 정렬 여부, 미만이면 None
    is_52w_low: bool

    momentum_score: float  # 0~100
    detail: str
    score_breakdown: dict = field(default_factory=dict)


class Ma20PullbackScorer:
    """일봉 시계열에서 MA20 눌림목 신호를 평가한다.

    Parameters
    ----------
    ma20_tolerance: float = 0.02
    vol_ratio_min: float = 1.3
    near_52w_low_factor: float = 1.03
    """

    def __init__(
        self,
        ma20_tolerance: float = MA20_TOLERANCE,
        vol_ratio_min: float = VOL_RATIO_MIN,
        near_52w_low_factor: float = NEAR_52W_LOW_FACTOR,
    ) -> None:
        self._tol = ma20_tolerance
        self._vol_min = vol_ratio_min
        self._near_low_factor = near_52w_low_factor
        self.last_reject_reason: str | None = None

    def score(self, stock_code: str, daily_candles: list[dict]) -> Ma20PullbackScore | None:
        """진입 조건을 모두 충족하면 점수를, 아니면 None.

        Parameters
        ----------
        daily_candles: 최신→과거 순서. 각 dict = {open, high, low, close, volume}.
                       최소 MA_PERIOD+1 = 21개 필요.
        """
        self.last_reject_reason = None

        if len(daily_candles) < MA_PERIOD + 1:
            self.last_reject_reason = f"insufficient_candles({len(daily_candles)}<{MA_PERIOD + 1})"
            return None

        close = float(daily_candles[0]["close"])
        if close <= 0:
            self.last_reject_reason = f"invalid_price({close})"
            return None

        prev_close = float(daily_candles[1]["close"])
        volume = int(daily_candles[0]["volume"])

        # MA20 / vol_avg20 — 현재 봉 포함 직전 20일 평균
        closes_20 = [float(c["close"]) for c in daily_candles[:MA_PERIOD]]
        ma20 = sum(closes_20) / MA_PERIOD
        if ma20 <= 0:
            self.last_reject_reason = f"invalid_ma20({ma20})"
            return None

        volumes_20 = [float(c["volume"]) for c in daily_candles[:VOL_AVG_PERIOD]]
        vol_avg20 = sum(volumes_20) / VOL_AVG_PERIOD

        # 52주 저점 가드 (다른 게이트보다 먼저 — 추세 하락 종목 조기 차단)
        lookback = min(LOOKBACK_52W, len(daily_candles))
        lows = [float(c["low"]) for c in daily_candles[:lookback]]
        week52_low = min(lows) if lows else close
        is_52w_low = close <= week52_low * self._near_low_factor
        if is_52w_low:
            self.last_reject_reason = f"near_52w_low(close={int(close)} vs low={int(week52_low)} +3%)"
            return None

        # 게이트 1: MA20 ±2% 거리
        ma20_diff_pct = (close - ma20) / ma20
        if abs(ma20_diff_pct) > self._tol:
            self.last_reject_reason = f"not_near_ma20(diff={ma20_diff_pct:+.2%}>{self._tol:.0%})"
            return None

        # 게이트 2: 반등
        is_rebound = close > prev_close
        if not is_rebound:
            self.last_reject_reason = f"no_rebound(close={int(close)}<=prev={int(prev_close)})"
            return None
        rebound_pct = (close - prev_close) / prev_close if prev_close > 0 else 0.0

        # 게이트 3: 거래량 1.3×
        volume_ratio = volume / vol_avg20 if vol_avg20 > 0 else 0.0
        if volume_ratio < self._vol_min:
            self.last_reject_reason = f"low_volume(ratio={volume_ratio:.2f}<{self._vol_min:.2f})"
            return None

        # MA60 추세 정렬 (참고 점수)
        is_above_ma60: bool | None = None
        if len(daily_candles) >= MA60_PERIOD:
            ma60 = sum(float(c["close"]) for c in daily_candles[:MA60_PERIOD]) / MA60_PERIOD
            is_above_ma60 = close > ma60

        # ── 종합 점수 (0~100) ─────────────────────────────────────
        breakdown: dict[str, float] = {}

        # 1. MA20 근접도 0~30점 (가까울수록 좋음)
        s_prox = max(0.0, 30.0 * (1.0 - abs(ma20_diff_pct) / self._tol))
        breakdown["ma20_proximity"] = round(s_prox, 1)

        # 2. 거래량 강도 0~30점 (1.3×→0점, 2.5×+→30점 선형)
        vol_excess = max(0.0, volume_ratio - self._vol_min)
        s_vol = min(30.0, vol_excess / (2.5 - self._vol_min) * 30.0)
        breakdown["volume_strength"] = round(s_vol, 1)

        # 3. 반등 강도 0~25점 (전일 대비 0%→0점, 3%+→25점)
        s_rebound = min(25.0, max(0.0, rebound_pct / 0.03 * 25.0))
        breakdown["rebound_strength"] = round(s_rebound, 1)

        # 4. 추세 정렬 0~15점 (close>MA60이면 만점, 데이터 부족이면 중간값)
        if is_above_ma60 is True:
            s_trend = 15.0
        elif is_above_ma60 is False:
            s_trend = 0.0
        else:
            s_trend = 7.5
        breakdown["trend_alignment"] = s_trend

        momentum_score = min(100.0, max(0.0, s_prox + s_vol + s_rebound + s_trend))
        breakdown["total"] = round(momentum_score, 1)

        detail = (
            f"MA20={int(ma20):,} ({ma20_diff_pct:+.2%}) | "
            f"반등 +{rebound_pct:.2%} | "
            f"거래량 {volume_ratio:.2f}× (avg={int(vol_avg20):,}) | "
            f"점수={momentum_score:.0f}/100"
        )

        return Ma20PullbackScore(
            stock_code=stock_code,
            current_price=int(close),
            prev_close=int(prev_close),
            ma20=ma20,
            ma20_diff_pct=ma20_diff_pct,
            is_rebound=is_rebound,
            rebound_pct=rebound_pct,
            volume=volume,
            volume_avg_20=vol_avg20,
            volume_ratio=volume_ratio,
            is_above_ma60=is_above_ma60,
            is_52w_low=is_52w_low,
            momentum_score=momentum_score,
            detail=detail,
            score_breakdown=breakdown,
        )
