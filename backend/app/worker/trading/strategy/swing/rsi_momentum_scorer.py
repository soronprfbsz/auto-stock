"""RSI 과매도 + 모멘텀 스코어링 — jabberw0ckee 전략 국내 적용

Reddit r/swingtrading + r/algotrading 전략 요약:
  - 고성과 모멘텀 주식(3~12M 상위)이 RSI<30 과매도에 빠질 때 매수
  - 근거: Momentum Effect — 6~12개월 고성과 주식은 이후 1~3개월도 아웃퍼폼
  - 익절: +3% 고정 또는 볼린저 상단 터치
  - 손절: 없음(우량 모멘텀주는 과매도 후 반드시 회복) — Soft Stop만 적용

국내 적용 변경:
  - PEG/애널리스트 목표가 대신 수급(외국인+기관) 방향 사용
  - VKOSPI 수준으로 VIX 대체
  - 52주 신저가 종목 제외 (하락추세 vs 눌림 구분)
  - 볼린저 하단 이탈 추가 확인으로 신뢰도 강화
"""

from dataclasses import dataclass, field

from app.worker.trading.strategy.scalping.indicators.bollinger import BollingerBandIndicator
from app.worker.trading.strategy.scalping.indicators.rsi import RsiIndicator


@dataclass
class RsiMomentumScore:
    """RSI 모멘텀 스코어 결과"""

    stock_code: str
    current_price: int  # 스캔 시점 현재가 (일봉 최근 종가)
    rsi_current: float  # 현재 RSI(14)
    rsi_prev: float  # 전일 RSI(14)
    is_new_crossover: bool  # True = 전일≥30 & 오늘<30 (신규 과매도 진입)

    momentum_score: float  # 종합 점수 0~100 (매수 임계값: 기본 40)

    performance_3m: float  # 3개월 수익률 (0.15 = +15%)
    performance_6m: float  # 6개월 수익률
    performance_12m: float  # 12개월 수익률 — Jegadeesh-Titman 모멘텀 표준 기간
    from_high_pct: float  # 52주 고점 대비 낙폭 (0.20 = 20% 하락)

    bb_position: str  # "below_lower" | "at_lower" | "above_lower"
    bb_upper: float | None  # 볼린저 상단 (익절 참고선)
    bb_lower: float | None  # 볼린저 하단

    volume_ok: bool  # 최근 거래량 정상 여부
    is_52w_low: bool  # 52주 신저가 근처 (진입 금지 플래그)

    detail: str  # 사람이 읽을 수 있는 요약

    # 개별 점수 구성 (디버그용)
    score_breakdown: dict = field(default_factory=dict)


class RsiMomentumScorer:
    """일봉 데이터로 RSI 모멘텀 스코어를 계산한다.

    Parameters:
        min_rsi_threshold: RSI 기준선 (기본 30). 이 이하여야 신호 생성.
        min_3m_performance: 최소 3개월 성과 (기본 0.0). 음수 성과 종목 제외.
        min_score: 신호 반환 최소 점수 (기본 0 — 호출자가 결정).
    """

    def __init__(
        self,
        min_rsi_threshold: float = 30.0,
        min_3m_performance: float = 0.0,
    ) -> None:
        self._rsi_threshold = min_rsi_threshold
        self._min_3m_perf = min_3m_performance
        self._rsi = RsiIndicator(period=14)
        self._bb = BollingerBandIndicator(period=20, num_std=2.0)
        # 직전 score() 호출에서 None을 반환한 이유. 호출자가 진단 로그에 사용한다.
        # 종목별 병렬 호출은 없으므로 인스턴스 상태로 충분.
        self.last_reject_reason: str | None = None

    def score(self, stock_code: str, daily_candles: list[dict]) -> RsiMomentumScore | None:
        """일봉 리스트에서 RSI 모멘텀 스코어를 계산한다.

        Parameters:
            daily_candles: 최신→과거 순서, 각 dict = {open, high, low, close, volume}.
                           최소 20개 필요. 130개 이상 권장 (6M 성과 계산).

        Returns:
            RsiMomentumScore if RSI<30 조건 충족, otherwise None.
        """
        self.last_reject_reason = None

        if len(daily_candles) < 20:
            self.last_reject_reason = f"insufficient_candles({len(daily_candles)}<20)"
            return None

        closes = [float(c["close"]) for c in daily_candles]
        volumes = [int(c["volume"]) for c in daily_candles]
        current_price = closes[0]
        if current_price <= 0:
            self.last_reject_reason = f"invalid_price({current_price})"
            return None

        # ── RSI 계산 ──────────────────────────────────────────
        rsi_now = self._rsi.calculate(closes)
        rsi_current = rsi_now.get("rsi")
        if rsi_current is None:
            self.last_reject_reason = "rsi_calc_failed(indicator returned None)"
            return None
        if rsi_current >= self._rsi_threshold:
            self.last_reject_reason = f"rsi_not_oversold({rsi_current:.1f}>={self._rsi_threshold:.0f})"
            return None  # 과매도 아님

        rsi_prev_result = self._rsi.calculate(closes[1:]) if len(closes) > 16 else {}
        rsi_prev = rsi_prev_result.get("rsi") or rsi_current
        is_new_crossover = rsi_prev >= self._rsi_threshold

        # ── 볼린저 밴드 ────────────────────────────────────────
        bb_result = self._bb.calculate(closes)
        bb_lower = bb_result.get("lower")
        bb_upper = bb_result.get("upper")

        if bb_lower and current_price <= bb_lower:
            bb_position = "below_lower"
        elif bb_lower and current_price <= bb_lower * 1.005:
            bb_position = "at_lower"
        else:
            bb_position = "above_lower"

        # ── 수익률 계산 ────────────────────────────────────────
        # 3개월 ≈ 65 거래일
        lookback_3m = min(65, len(daily_candles) - 1)
        price_3m = daily_candles[lookback_3m]["close"]
        performance_3m = (current_price - price_3m) / price_3m if price_3m > 0 else 0.0

        # 6개월 ≈ 130 거래일
        lookback_6m = min(130, len(daily_candles) - 1)
        price_6m = daily_candles[lookback_6m]["close"]
        performance_6m = (current_price - price_6m) / price_6m if price_6m > 0 else 0.0

        # 12개월 ≈ 260 거래일 — Jegadeesh-Titman(1993) 모멘텀 효과 기준 기간
        lookback_12m = min(260, len(daily_candles) - 1)
        price_12m = daily_candles[lookback_12m]["close"]
        performance_12m = (current_price - price_12m) / price_12m if price_12m > 0 else 0.0

        # ── 52주 고점/저점 ─────────────────────────────────────
        lookback_52w = min(260, len(daily_candles))
        week52_highs = [c["high"] for c in daily_candles[:lookback_52w]]
        week52_lows = [c["low"] for c in daily_candles[:lookback_52w]]
        week52_high = max(week52_highs) if week52_highs else current_price
        week52_low = min(week52_lows) if week52_lows else current_price
        from_high_pct = (week52_high - current_price) / week52_high if week52_high > 0 else 0.0

        # 52주 신저가 근처(3% 이내) — 하락 추세 가능성, 진입 금지
        is_52w_low = current_price <= week52_low * 1.03

        # ── 거래량 정상성 ───────────────────────────────────────
        # 최근 5일 평균 >= 20일 평균의 30% (유동성 최소 확인)
        avg_vol_20 = sum(volumes[1:21]) / 20 if len(volumes) >= 21 else 0
        avg_vol_5 = sum(volumes[:5]) / 5 if len(volumes) >= 5 else 0
        volume_ok = (avg_vol_5 >= avg_vol_20 * 0.3) if avg_vol_20 > 0 else True

        # ── 진입 배제 조건 ─────────────────────────────────────
        if is_52w_low:
            self.last_reject_reason = f"near_52w_low(price={int(current_price)} vs low={int(week52_low)} +3%)"
            return None
        if performance_3m < self._min_3m_perf:
            self.last_reject_reason = f"weak_momentum(3m={performance_3m:+.1%}<min={self._min_3m_perf:+.1%})"
            return None  # 모멘텀 없는 종목 제외

        # ── 종합 점수 계산 (0~100) ─────────────────────────────
        breakdown: dict[str, float] = {}

        # 1. 모멘텀 가중 성과 (0~45점) — 3M/6M/12M 가중 결합
        # 가중치: 3M 30% / 6M 30% / 12M 40% (장기 모멘텀 약간 더 무겁게,
        # Jegadeesh-Titman 12개월 모멘텀 효과를 기준 축으로 두되 단기 추세도 반영).
        # 학술 표준 12-1 momentum(최근 1개월 제외)은 미적용 — 단순화 버전.
        # 가중 성과 0~50% 구간에서 0~45점 선형.
        weighted_perf = 0.3 * performance_3m + 0.3 * performance_6m + 0.4 * performance_12m
        s_momentum = min(45.0, max(0.0, weighted_perf / 0.50 * 45))
        breakdown["momentum_weighted"] = round(s_momentum, 1)
        breakdown["perf_3m"] = round(performance_3m * 100, 1)
        breakdown["perf_6m"] = round(performance_6m * 100, 1)
        breakdown["perf_12m"] = round(performance_12m * 100, 1)

        # 3. 52주 고점 대비 낙폭 (0~20점)
        # 최적 낙폭 15~35% (너무 안 빠지면 매력 없음, 너무 많이 빠지면 추세 전환)
        if 0.08 <= from_high_pct <= 0.55:
            # 25% 낙폭에서 최대 20점, 양방향으로 감소
            s_drop = max(0.0, 20.0 - abs(from_high_pct - 0.25) * 80)
        else:
            s_drop = 0.0
        breakdown["52w_drawdown"] = round(s_drop, 1)

        # 4. 볼린저 밴드 위치 (0~15점)
        if bb_position == "below_lower":
            s_bb = 15.0
        elif bb_position == "at_lower":
            s_bb = 10.0
        else:
            s_bb = 0.0
        breakdown["bb_position"] = s_bb

        # 5. 신규 크로스오버 보너스 (0~10점)
        # 신규일수록 평균회귀 여력 최대 — 이미 RSI<30 지속 중이면 점수 낮음
        s_cross = 10.0 if is_new_crossover else _crossover_age_score(rsi_current)
        breakdown["crossover"] = round(s_cross, 1)

        # 6. 거래량 정상성 (0~10점)
        s_vol = 10.0 if volume_ok else 3.0
        breakdown["volume"] = s_vol

        momentum_score = min(100.0, max(0.0, s_momentum + s_drop + s_bb + s_cross + s_vol))
        breakdown["total"] = round(momentum_score, 1)

        detail = (
            f"RSI={rsi_current:.1f}(전일={rsi_prev:.1f}, "
            f"{'신규크로스' if is_new_crossover else '지속'}) | "
            f"3M={performance_3m:+.1%} 6M={performance_6m:+.1%} 12M={performance_12m:+.1%} "
            f"(가중={weighted_perf:+.1%}) | "
            f"고점대비-{from_high_pct:.1%} | BB={bb_position} | "
            f"점수={momentum_score:.0f}/100"
        )

        return RsiMomentumScore(
            stock_code=stock_code,
            current_price=int(current_price),
            rsi_current=rsi_current,
            rsi_prev=rsi_prev,
            is_new_crossover=is_new_crossover,
            momentum_score=momentum_score,
            performance_3m=performance_3m,
            performance_6m=performance_6m,
            performance_12m=performance_12m,
            from_high_pct=from_high_pct,
            bb_position=bb_position,
            bb_upper=bb_upper,
            bb_lower=bb_lower,
            volume_ok=volume_ok,
            is_52w_low=is_52w_low,
            detail=detail,
            score_breakdown=breakdown,
        )


def _crossover_age_score(rsi: float) -> float:
    """RSI가 30 미만이지만 신규 크로스가 아닐 때, RSI 값이 낮을수록 점수 낮음.
    (과매도가 길어질수록 추가 하락 위험 증가)
    """
    if rsi <= 20:
        return 2.0  # 극단적 과매도 — 반등 가능하지만 위험 높음
    if rsi <= 25:
        return 5.0
    return 7.0  # 29~25 구간 — 아직 비교적 신선
