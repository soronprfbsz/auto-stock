"""틱 기반 스캘핑 신호 평가기 (Shadow Mode).

4대 신호 (stock-expert 제안):
    1. 호가 불균형  — bid/ask 1~2단 비율 ≥ 1.3
    2. 체결 임펄스  — 1초 체결 건수가 직전 5초 평균의 3배 이상
    3. 거래량 스파이크 — 1초 체결량이 일평균 거래량의 2% 이상
    4. 모멘텀 돌파 — 전일 종가 +0.8% 이상 + 당일 고가 돌파

**Shadow Mode**: 이 클래스는 실제 매수 주문을 발행하지 않는다. 신호 감지
시점에 구조화된 로그만 남겨 Phase 1 에서 신호 품질/빈도를 측정한다.

4개 신호 중 `min_signals` 개 이상 동시 만족 시 신호 기록. Phase 2 에서
이 임계와 조합 규칙을 튜닝한 뒤 실거래로 전환한다.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import structlog

from app.common.market.timezone import KST
from app.worker.trading.strategy._shared.tick.orderbook import OrderbookSnapshot
from app.worker.trading.strategy._shared.tick.tick_window import TickWindow

logger = structlog.get_logger().bind(component="scalping_tick_evaluator")


# ── 임계값 (Phase 1 관측 기본값 — stock-expert 제안) ────────────
IMBALANCE_RATIO_THRESHOLD = 1.3
IMBALANCE_DEPTH = 2  # 1~2단
IMPULSE_TICK_WINDOW_SEC = 1.0
IMPULSE_BASELINE_WINDOW_SEC = 5.0
IMPULSE_MULTIPLIER = 3.0
VOLUME_SPIKE_RATIO = 0.02  # 일평균 거래량의 2%
VOLUME_SPIKE_WINDOW_SEC = 1.0
SIGNAL_COOLDOWN_SEC = 10.0  # 동일 종목 재신호 쿨다운 (반복 매매 → 단축)
WARMUP_MIN_TICKS = 10  # baseline 윈도우에 최소 N틱 쌓여야 impulse 판정 허용

# ── 한봉호 스타일 레인지 매매 ────────────────────────────
RANGE_MIN_WIDTH_PCT = 0.3  # 최소 변동 구간 폭 (너무 좁으면 의미 없음)
# 2026-05-15 게이트 효용성 분석: 0.3 컷에서 pos=0.33/0.36/0.40/0.43 차단 다수,
# 14일 분포 35%가 차단 후 +0.3% 이상 상승 → 0.3 → 0.4 완화로 진입 기회 회복.
RANGE_BOTTOM_THRESHOLD = 0.4  # 하단 40% 이내에서 매수 (0.0=바닥, 1.0=천장)
RANGE_TOP_THRESHOLD = 0.7  # 상단 30% 이내에서 매도 (exit에서 사용)

# ── 스크리닝 사전 게이트 (3대 원칙) — 확실한 종목만 진입 ──
# 기본값: DB 설정(StrategyConfig.screener)에서 주입되지 않을 경우 사용
# 1. 우상향 추세: 전일 대비 최소 상승률
DEFAULT_MIN_CHANGE_PCT = 1.0  # +1.0% 이상 확실한 상승 중
# 2. 추적 매수세: 체결강도 임계 (120 이상 = 매수 체결 강한 우위 — 마하세븐 원칙 근접)
DEFAULT_MIN_EXEC_STRENGTH = 100.0  # 2026-05-15 단조성 분석: 100-104 구간 p50=+0.186%, 익절률 27.7% (가장 수익적)
# 2-b. 상한가 근접 차단 — 한국 ±30% 일일 제한.
# 정확한 임계: buy × (1+TP) ≤ 1.30 × prev_close → entry_cap = 1.30/(1+TP) − 1.
# 스캘핑 TP_max=2.0% 기준 이론 상한은 27.45%, 슬리피지 0.5%p 반영해 27%로 설정.
# 곱셈식이 아닌 단순 뺄셈(30-TP=28%)은 TP 발동가가 상한가를 넘어 영원히 안 터지는
# 경계이므로 피한다.
DEFAULT_MAX_CHANGE_PCT = 27.0
# 3. 거래량 급증: 일평균 대비 최소 비율 (60초 윈도우 기준)
DEFAULT_MIN_VOLUME_RATIO = 0.003  # 60초간 일평균의 0.3% 이상 (2026-05-15 분석: 차단 -1% 손실 비율 3%로 보호력 미약)

# ── 체결강도 급등 감지 (수급 급변) ──────────────────────
# 최근 1초 체결강도가 직전 5초 평균 대비 이 비율 이상이면 "수급 급변"
STRENGTH_SURGE_RATIO = 1.5  # 1.5배 급등
STRENGTH_SURGE_MIN = 150.0  # 급등 시 절대값도 150 이상이어야

# ── 당일 추세 필터 ──
# 60초 VWAP보다 현재가가 이 비율 이상 낮으면 "하락 추세"로 보고 진입 차단.
VWAP_DROP_BLOCK_PCT = (
    0.008  # 0.8% 이상 VWAP 아래 = 차단 (2026-05-15 분석: 0.3% 컷은 차단 후 2분 평균 +0.13%, 35%가 +0.3% 이상 상승)
)

# 당일 고가/시가 대비 이탈 필터 (마하세븐 "상승 추세 유지" 확인)
# 두 조건 모두 만족 시에만 차단(AND). 둘 중 하나 통과하면 눌림으로 간주.
# - 고가 대비 -2%↓: 고점에서 꺾였다는 신호
# - 시가 대비 -0.5%↓: 당일 상승 출발선까지 무너졌다는 신호
DAY_DROP_FROM_HIGH_PCT = -0.02  # 당일 고가 대비 -2% 이하 이탈
DAY_DROP_FROM_OPEN_PCT = -0.005  # 당일 시가 대비 -0.5% 이하 이탈

# 떨어지는 칼날 단독 게이트 — 위 day_downtrend(AND) 와 별개로, drop_from_high 만
# 너무 크게 빠진 종목은 시가 위에 있어도 진입 차단. 마하세븐 "떨어지는 칼날은 잡지 마라".
# 운영 사고(2026-05-15 휴림로봇 090710): 갭상승 후 4시간+ 지속 하락(-10.48% from high)
# 종목에 시가 위(+3.46%)라는 이유로 day_downtrend 게이트가 통과 → 같은 칼날 3회 손절.
# 0 = 비활성. 권장: -0.07 (-7% 이상 하락이면 단독 차단).
MAX_DROP_FROM_HIGH_SINGLE_PCT = 0.0

# Gap 3 — 비활성 종목 배제 (장전 재료 급등 판정)
# 전일 거래량이 20일 일평균의 이 비율 미만이면 "잠자던 종목이 당일 새 재료로 깨어남"
# → 마하세븐 "기존에 분석된 종목만" 원칙 부합
INACTIVE_PREV_DAY_RATIO = 0.10  # 전일 거래량 / 일평균 < 10% = 비활성

# Gap 2 — 1파 매수 (고점 후 첫 눌림만)
# 고가 갱신 이후 range_bottom 시도를 N회까지만 허용. 이상은 "돌파 실패" 간주.
# 2026-05-15 게이트 효용성 분석: 14일 39건 차단, -1% 손실 사례 0건, 38%가 +0.3% 이상 상승,
# 평균 +0.302% (전 게이트 최대 헛수고). 마하세븐 "Gap 2" 원칙은 데이터상 미작동.
# 1 → 5 로 사실상 비활성화 (필요 시 SystemSetting에서 다시 좁힐 수 있음).
MAX_PULLBACK_ATTEMPTS_PER_WAVE = 5

# Gap 1 — 대장주 판정 (당일 시장 주도주인가)
# 당일 고가가 전일 종가 대비 이 비율 이상 상승해야 "대장주"로 간주
MIN_DAY_HIGH_CHANGE_PCT = 0.03  # 고가 기준 +3% 이상 상승

# 5분봉 추세 게이트 (옵션 B+D — 마하세븐 원칙 + 눌림목 호환)
# 옵션 B: 직전 3개 5분봉이 모두 음봉이면 차단 (하락 가속)
# 옵션 D: 직전 3개 5분봉의 종가가 strictly decreasing이면 차단 (거시 약세)
# 그 외는 통과 — 눌림목 진입(1~2봉 음봉, 마지막 회복) 허용.
# 2026-04-27: 기존 "양봉 N/3 이상 + last_close 상승" 강제는 마하세븐의 눌림목 매매 원칙과
# 직접 모순되어 폐기. 아래 두 상수/파라미터는 후방 호환을 위해 유지하되 새 로직에서 사용 안 함.
MIN_5M_UP_CANDLES = 2  # deprecated — 새 게이트는 옵션 B+D 사용
REQUIRE_5M_RISING_CLOSE = False  # deprecated — 새 게이트는 옵션 B+D 사용

# range_bottom_entry 매크로 컨텍스트 게이트 (5/8 09:35 휴림로봇 13,430 사고 대응).
# 마하세븐 "1차 눌림 vs distribution top" 구분 — 차트 패턴 기반.
#
# 1차 눌림 (매수 시점): 매도세 약화, 매수세 회복, 가격 안정화
# distribution top (천장 매수): 매도세 지속, 매수세 약화, 가격 추가 하락
#
# 절대 % 임계(고점 근접도)는 마하세븐 정통과 어긋나 폐기 — 진짜 1차 눌림(고점-1~5%)
# 영역까지 차단하기 때문. 차트 패턴 기반 3가지 미시 신호로 대체.
RANGE_BOTTOM_BEARISH_CANDLES = 2  # 직전 5분봉 N개 연속 음봉이면 신호 무력화 (매크로 추세 꺾임)
RANGE_BOTTOM_STRENGTH_FADE_RATIO = 0.7  # 최근 15s 체결강도 < 60s 평균 × 이 비율 → 차단 (매수세 회복 안 함)
RANGE_BOTTOM_RECENT_FALL_PCT = 0.7  # 최근 15s 가격 변화 < -이 % → 차단 (바닥 안정화 안 함, 추가 하락 중)
# 0.3 → 0.5 → 0.7 완화 (2026-05-15: -0.54/-0.55/-0.56/-0.61% 등 임계값 살짝 넘는 노이즈 차단 다수)
RANGE_BOTTOM_RECENT_FALL_60S_PCT = 1.0  # 최근 60s 가격 변화 < -이 % → 차단 (완만한 falling-knife)
# 15s 게이트는 매 구간 ~-0.33%인 완만한 칼날(60s에 -1%+)을 놓침. 2026-06-08 한켐(457370):
# vwap_gap=-0.55% 통과했으나 60s -1.33% 급락 중 진입 → 즉시 -2% 손절. cf(N=169) 보수값 -1.0%.

# A — trade_sign 기반 매수/매도 체결량 분리 (마하세븐 "매수세 우위 확인")
# 1차 눌림이면 바닥 부근에서 매수 체결 비율이 회복 (≥ 35%). distribution 이면 매도가 우위.
RANGE_BOTTOM_BUY_RATIO_MIN = (
    0.30  # 최근 15s 매수 체결 비율 < 이 값 → 차단 (2026-05-15: 0.30~0.35 임계값 살짝 미달 차단 다수)
)

# B — 호가 imbalance 시계열 추세 (마하세븐 "호가창 흐름")
# 단발 imbalance 가 아닌 *지속성* 으로 매도세 판단.
# 1차 눌림이면 imbalance 회복 추세. distribution 이면 매도 우세 지속.
ORDERBOOK_HISTORY_MAXLEN = 20  # 호가 스냅샷 deque 최대 길이 (~10s, 호가 0.5s 간격 가정)
RANGE_BOTTOM_OB_TREND_MIN = 0.7  # 최근 5개 imbalance 평균 < 이 값 → 차단 (매도세 지속)

# E — 매수 1단 호가 잔량 두께 (마하세븐 "지지선 강도")
# 매수 1단 잔량이 매도 1단의 X% 미만이면 지지선 약함 → 차단.
RANGE_BOTTOM_BID_WALL_RATIO_MIN = 0.5  # bid_qtys[0] / ask_qtys[0] < 이 값 → 차단

# 실시간 유동성 필터 — 60초 동안 N틱 미만이면 "호가 갱신 멈춤" 으로 보고 진입 차단.
# 운영 데이터(2026-05-04) 분석에서 대창(012800)이 30~50 ticks/min 구간에서 손실 누적.
# 0 = 비활성. 권장: 60 (= 1 tick/sec).
DEFAULT_MIN_TICK_RATE_PER_MIN = 0
TICK_RATE_WINDOW_SEC = 60.0  # 측정 윈도우 (60초)

# 저가주 실시간 차단 — 호가단위 비율 큰 종목 진입 거부.
# screener (StockScreener) 단계에서 1차 차단되지만, momentum_exception 우회로 통과한
# 종목을 tick 단계에서 한 번 더 거른다.
DEFAULT_MIN_PRICE = 0  # 0 = 비활성. 권장: 3000 (3000원 미만 차단)

# 점심시간 진입 일시정지 — 저유동·저변동성 구간 신규 진입 차단 (보유 청산은 계속).
# 운영 DB 30일 분석: 스캘핑 trade 가 09:30~11:00 누적 +7.33 vs 11:30 이후 -8.63 으로
# 부호 역전. hhmm(시*100+분) 정수로 비교. start 또는 end 가 0 이면 게이트 비활성.
DEFAULT_LUNCH_PAUSE_START_HHMM = 0  # 0 = 비활성. 운영 권장: 1115
DEFAULT_LUNCH_PAUSE_END_HHMM = 0  # 0 = 비활성. 운영 권장: 1330 (오후장 재개)

# 시초가 후 N분간 추세 게이트(day/5min_downtrend·strength_low·below_vwap) skip — warmup 데이터 부족
# 으로 시초가에 헛발동하는 게이트들을 건너뛴다(09:00~09:30 한정 [GE] cf.py 검증으로 과차단 확인).
# 0 = 비활성. 운영 권장: 30 (KST 09:00~09:30).
DEFAULT_TREND_GATE_WARMUP_MIN = 0

# ── 진입창 마감 (오전 한정 전략용 — 일반 게이트) ──
# now_hhmm(시*100+분) >= max_entry_hhmm 이면 신규 진입 차단. 보유 청산은 영향 없음.
# 0 = 비활성. 예) scalping_vwap: 1100 (KST 09:00~10:59 한정 진입, 백테스트 hour≤10).
DEFAULT_MAX_ENTRY_HHMM = 0

# ── 진입 모드 (entry_mode) ──
# "multi_signal" (기본): 레인지 하단(range_bottom) + 확인 신호 ≥1개. 구 scalping 동작.
# "range_and_vwap": 레인지 하단 AND 당일 VWAP 근처/이하 (둘 다 필수, 확인신호 불요).
#   scalping_vwap 백테스트 C1: 오전 & change≤12 & range_position≤0.25 & price≤VWAP×(1+gap).
DEFAULT_ENTRY_MODE = "multi_signal"
# range_and_vwap 모드의 VWAP 이격 상한. price ≤ vwap*(1+gap). 0.002 = VWAP +0.2%까지 허용.
DEFAULT_VWAP_MAX_GAP_PCT = 0.0
# bounce-confirmation: 신호 즉시 진입 대신 저점(running_min) 대비 +pct 회복을 확인한 tick 에서
# 진입(window 내 미회복이면 skip = 떨어지는 칼날 회피). 0.0 = 비활성(현행 즉시 진입).
DEFAULT_BOUNCE_CONFIRM_PCT = 0.0
DEFAULT_BOUNCE_CONFIRM_WINDOW_SEC = 120
# bounce 모멘텀 가드: 저점+pct 회복 tick 에서 최근 60초 가격변화율(%)이 이 값 미만이면
# 진입 보류(대기 유지). 단일 최저틱 반등이 떨어지는 칼날의 데드캣일 수 있어, 60초 추세가
# 실제로 flat/up 으로 돌았는지 추가 확인. None = 비활성(현행 동작). 0.0 = flat-or-up 요구.
DEFAULT_BOUNCE_MIN_RECENT_60S_PCT: float | None = None

# ── Shadow capture 임계값 (Task 2 에서 signal_shadow 필터에 사용) ────────────
SHADOW_FLOOR = 1.0  # near-miss 기록 imbalance 하한
SHADOW_RANGE_CEIL = 0.6  # near-miss 기록 range_position 상한


def is_near_miss(details: dict | None) -> bool:
    """details 딕셔너리가 near-miss 기준을 만족하는지 판정.

    imbalance_ratio >= SHADOW_FLOOR 또는 range_position <= SHADOW_RANGE_CEIL
    중 하나라도 해당하면 signal_shadow 기록 대상.
    details 가 None 이거나 빈 dict 이면 False.
    """
    if not details:
        return False
    imb = details.get("imbalance_ratio")
    pos = details.get("range_position")
    return (imb is not None and imb >= SHADOW_FLOOR) or (pos is not None and pos <= SHADOW_RANGE_CEIL)


def _is_in_lunch_pause(now_hhmm: int, pause_start: int, pause_end: int) -> bool:
    """현재 시각(hhmm)이 점심 일시정지 구간 [start, end) 안인지 판정.

    start 또는 end 가 0(falsy)이면 게이트 비활성으로 보고 항상 False.
    end 는 미포함 — 재개 시각 정각은 통과한다.
    """
    if not pause_start or not pause_end:
        return False
    return pause_start <= now_hhmm < pause_end


def _is_after_morning(now_hhmm: int, max_entry_hhmm: int) -> bool:
    """현재 시각(hhmm)이 오전 진입창 마감(max_entry_hhmm) 이후인지 판정.

    max_entry_hhmm 가 0(falsy)이면 게이트 비활성으로 보고 항상 False.
    now_hhmm >= max_entry_hhmm 이면 True(신규 진입 차단). 예: max=1000 → 10:00 이상 차단.
    """
    if not max_entry_hhmm:
        return False
    return now_hhmm >= max_entry_hhmm


# Blacklist TTL (분) 기본값 — 종목이 사유별로 잠시 진입 평가에서 배제되는 시간.
# 운영 config 의 tick_screening.blacklist_ttl_min 으로 부분 override 가능.
# near_upper_limit 은 당일 마감까지로 고정 (상한 부근 종목은 종일 회피).
_DEFAULT_BLACKLIST_TTL_MIN: dict[str, int] = {
    "low_price": 5,
    "low_tick_rate": 1,
    "change_low": 5,
    "strength_very_low": 3,
}


@dataclass(slots=True)
class SignalEvent:
    """감지된 진입 신호 1건."""

    ts: datetime
    stock_code: str
    signals: list[str]  # 발동된 신호 이름 목록
    score: float  # 0.0 ~ 1.0 — 만족한 신호 / 4
    price: int
    details: dict = field(default_factory=dict)

    def primary_signal(self) -> str:
        priority = [
            "range_bottom_entry",
            "vwap_reversion_entry",
            "strength_surge",
            "orderbook_imbalance",
            "tick_impulse",
            "volume_spike",
        ]
        for p in priority:
            if p in self.signals:
                return p
        return self.signals[0] if self.signals else "unknown"


class TickEventEvaluator:
    """틱·호가 이벤트를 받아 4대 신호를 평가한다 (종목 단위 상태 보관).

    사용법:
        evaluator = TickEventEvaluator()
        evaluator.update_prev_close(code, prev_close)   # 개장 전 1회
        evaluator.update_day_avg_volume(code, avg_vol)  # 개장 전 1회
        evaluator.on_tick(code, parsed_tick)
        evaluator.on_orderbook(code, parsed_asking)
        signal = evaluator.evaluate(code)  # None 또는 SignalEvent
    """

    def __init__(
        self,
        min_signals: int = 2,
        *,
        min_change_pct: float = DEFAULT_MIN_CHANGE_PCT,
        max_change_pct: float = DEFAULT_MAX_CHANGE_PCT,
        min_exec_strength: float = DEFAULT_MIN_EXEC_STRENGTH,
        min_volume_ratio: float = DEFAULT_MIN_VOLUME_RATIO,
        vwap_drop_block_pct: float = VWAP_DROP_BLOCK_PCT,
        day_drop_from_high_pct: float = DAY_DROP_FROM_HIGH_PCT,
        day_drop_from_open_pct: float = DAY_DROP_FROM_OPEN_PCT,
        max_drop_from_high_single_pct: float = MAX_DROP_FROM_HIGH_SINGLE_PCT,
        inactive_prev_day_ratio: float = INACTIVE_PREV_DAY_RATIO,
        max_pullback_attempts_per_wave: int = MAX_PULLBACK_ATTEMPTS_PER_WAVE,
        min_day_high_change_pct: float = MIN_DAY_HIGH_CHANGE_PCT,
        min_5m_up_candles: int = MIN_5M_UP_CANDLES,
        require_5m_rising_close: bool = REQUIRE_5M_RISING_CLOSE,
        min_tick_rate_per_min: int = DEFAULT_MIN_TICK_RATE_PER_MIN,
        min_price: int = DEFAULT_MIN_PRICE,
        lunch_pause_start_hhmm: int = DEFAULT_LUNCH_PAUSE_START_HHMM,
        lunch_pause_end_hhmm: int = DEFAULT_LUNCH_PAUSE_END_HHMM,
        trend_gate_warmup_min: int = DEFAULT_TREND_GATE_WARMUP_MIN,
        blacklist_ttl_min: dict[str, int] | None = None,
        range_bottom_threshold: float = RANGE_BOTTOM_THRESHOLD,
        max_entry_hhmm: int = DEFAULT_MAX_ENTRY_HHMM,
        entry_mode: str = DEFAULT_ENTRY_MODE,
        vwap_max_gap_pct: float = DEFAULT_VWAP_MAX_GAP_PCT,
        bounce_confirm_pct: float = DEFAULT_BOUNCE_CONFIRM_PCT,
        bounce_confirm_window_sec: int = DEFAULT_BOUNCE_CONFIRM_WINDOW_SEC,
        bounce_min_recent_60s_pct: float | None = DEFAULT_BOUNCE_MIN_RECENT_60S_PCT,
    ) -> None:
        self._min_signals = min_signals
        self._min_change_pct = min_change_pct
        self._max_change_pct = max_change_pct
        self._min_exec_strength = min_exec_strength
        self._min_volume_ratio = min_volume_ratio
        self._vwap_drop_block_pct = vwap_drop_block_pct
        self._day_drop_from_high_pct = day_drop_from_high_pct
        self._day_drop_from_open_pct = day_drop_from_open_pct
        # 떨어지는 칼날 단독 게이트 — 음수만 의미(0 이상은 비활성). 양수가 들어오면 강제 0.
        self._max_drop_from_high_single_pct = (
            float(max_drop_from_high_single_pct) if max_drop_from_high_single_pct < 0 else 0.0
        )
        self._inactive_prev_day_ratio = inactive_prev_day_ratio
        self._max_pullback_attempts_per_wave = max_pullback_attempts_per_wave
        self._min_day_high_change_pct = min_day_high_change_pct
        self._min_5m_up_candles = min_5m_up_candles
        self._require_5m_rising_close = require_5m_rising_close
        self._min_tick_rate_per_min = max(0, int(min_tick_rate_per_min))
        self._min_price = max(0, int(min_price))
        self._lunch_pause_start_hhmm = max(0, int(lunch_pause_start_hhmm))
        self._lunch_pause_end_hhmm = max(0, int(lunch_pause_end_hhmm))
        self._trend_gate_warmup_min = max(0, int(trend_gate_warmup_min))
        self._range_bottom_threshold = float(range_bottom_threshold)
        self._max_entry_hhmm = max(0, int(max_entry_hhmm))
        self._entry_mode = entry_mode or DEFAULT_ENTRY_MODE
        self._vwap_max_gap_pct = float(vwap_max_gap_pct)
        self._bounce_confirm_pct = max(0.0, float(bounce_confirm_pct))
        self._bounce_confirm_window_sec = max(0, int(bounce_confirm_window_sec))
        self._bounce_min_recent_60s_pct = (
            float(bounce_min_recent_60s_pct) if bounce_min_recent_60s_pct is not None else None
        )
        self._blacklist_ttl_min: dict[str, int] = dict(_DEFAULT_BLACKLIST_TTL_MIN)
        if blacklist_ttl_min:
            for k, v in blacklist_ttl_min.items():
                if k in self._blacklist_ttl_min:
                    self._blacklist_ttl_min[k] = max(0, int(v))
        self._tick_windows: dict[str, TickWindow] = {}
        self._orderbooks: dict[str, OrderbookSnapshot] = {}
        # 호가 시계열 — 최근 N개 스냅샷(약 10s 분량). imbalance 추세 추적용.
        # 5/8 사고 분석 후 추가 — 단발 imbalance 가 아닌 *지속성* 으로 매도세 판단.
        self._orderbook_history: dict[str, deque[OrderbookSnapshot]] = {}
        self._prev_close: dict[str, float] = {}
        self._day_avg_volume: dict[str, int] = {}
        self._day_high: dict[str, int] = {}
        # 당일 시가 (engine _daily_open_cache 주입 or 첫 틱 가격으로 근사)
        self._day_open: dict[str, float] = {}
        # 전일 거래량 — 장전 재료 급등 종목 식별용 (전일 비활성이면 배제)
        self._prev_day_volume: dict[str, int] = {}
        # 1파 판정용 — 당일 고가 갱신 이후 range_bottom 시도 카운터
        self._day_high_last_update_ts: dict[str, datetime] = {}
        self._pullback_attempts_since_high: dict[str, int] = {}
        # 5분봉 추세 게이트용 — engine의 1분봉 (최신 먼저) 리스트 참조
        self._minute_candles: dict[str, list] = {}
        self._last_signal_ts: dict[str, datetime] = {}
        # bounce-confirmation 대기 상태: stock_code → {anchor_min, start_ts, signals, details}.
        # 신호 확정 시 즉시 진입 대신 여기 등록 → 후속 tick 에서 저점+pct 회복 시 진입/만료 시 skip.
        self._bounce_pending: dict[str, dict] = {}
        # 가망 없는 종목 블랙리스트: stock_code → (해제 시각, 사유 태그)
        # 게이트에서 큰 차이로 탈락(하락 종목, 체결강도 매우 낮음)하면 5분간 평가 스킵
        self._blacklist: dict[str, datetime] = {}
        self._blacklist_reasons: dict[str, str] = {}
        # 당일 누적 VWAP 트래커 — 60초 윈도우보다 안정적 (따라잡힘 방지)
        # tick 발생 시 장 시작부터 누적 (trade_value, volume)
        self._intraday_cum_value: dict[str, float] = {}
        self._intraday_cum_volume: dict[str, int] = {}
        self._intraday_reset_date: str = ""

    def configure_screening(
        self,
        *,
        min_change_pct: float | None = None,
        max_change_pct: float | None = None,
        min_exec_strength: float | None = None,
        min_volume_ratio: float | None = None,
        vwap_drop_block_pct: float | None = None,
        day_drop_from_high_pct: float | None = None,
        day_drop_from_open_pct: float | None = None,
        max_drop_from_high_single_pct: float | None = None,
        inactive_prev_day_ratio: float | None = None,
        max_pullback_attempts_per_wave: int | None = None,
        min_day_high_change_pct: float | None = None,
        min_5m_up_candles: int | None = None,
        require_5m_rising_close: bool | None = None,
        min_tick_rate_per_min: int | None = None,
        min_price: int | None = None,
        lunch_pause_start_hhmm: int | None = None,
        lunch_pause_end_hhmm: int | None = None,
        trend_gate_warmup_min: int | None = None,
        blacklist_ttl_min: dict[str, int] | None = None,
        range_bottom_threshold: float | None = None,
        max_entry_hhmm: int | None = None,
        entry_mode: str | None = None,
        vwap_max_gap_pct: float | None = None,
        bounce_confirm_pct: float | None = None,
        bounce_confirm_window_sec: int | None = None,
        bounce_min_recent_60s_pct: float | None = None,
    ) -> None:
        """DB 설정에서 로드된 스크리닝 임계값을 런타임에 주입."""
        if min_change_pct is not None:
            self._min_change_pct = min_change_pct
        if max_change_pct is not None:
            self._max_change_pct = max_change_pct
        if min_exec_strength is not None:
            self._min_exec_strength = min_exec_strength
        if min_volume_ratio is not None:
            self._min_volume_ratio = min_volume_ratio
        if vwap_drop_block_pct is not None:
            self._vwap_drop_block_pct = vwap_drop_block_pct
        if day_drop_from_high_pct is not None:
            self._day_drop_from_high_pct = day_drop_from_high_pct
        if day_drop_from_open_pct is not None:
            self._day_drop_from_open_pct = day_drop_from_open_pct
        if max_drop_from_high_single_pct is not None:
            v = float(max_drop_from_high_single_pct)
            self._max_drop_from_high_single_pct = v if v < 0 else 0.0
        if inactive_prev_day_ratio is not None:
            self._inactive_prev_day_ratio = inactive_prev_day_ratio
        if max_pullback_attempts_per_wave is not None:
            self._max_pullback_attempts_per_wave = max_pullback_attempts_per_wave
        if min_day_high_change_pct is not None:
            self._min_day_high_change_pct = min_day_high_change_pct
        if min_5m_up_candles is not None:
            self._min_5m_up_candles = int(min_5m_up_candles)
        if require_5m_rising_close is not None:
            self._require_5m_rising_close = bool(require_5m_rising_close)
        if min_tick_rate_per_min is not None:
            self._min_tick_rate_per_min = max(0, int(min_tick_rate_per_min))
        if min_price is not None:
            self._min_price = max(0, int(min_price))
        if lunch_pause_start_hhmm is not None:
            self._lunch_pause_start_hhmm = max(0, int(lunch_pause_start_hhmm))
        if lunch_pause_end_hhmm is not None:
            self._lunch_pause_end_hhmm = max(0, int(lunch_pause_end_hhmm))
        if trend_gate_warmup_min is not None:
            self._trend_gate_warmup_min = max(0, int(trend_gate_warmup_min))
        if blacklist_ttl_min:
            for k, v in blacklist_ttl_min.items():
                if k in self._blacklist_ttl_min:
                    self._blacklist_ttl_min[k] = max(0, int(v))
        if range_bottom_threshold is not None:
            self._range_bottom_threshold = float(range_bottom_threshold)
        if max_entry_hhmm is not None:
            self._max_entry_hhmm = max(0, int(max_entry_hhmm))
        if entry_mode is not None:
            self._entry_mode = entry_mode
        if vwap_max_gap_pct is not None:
            self._vwap_max_gap_pct = float(vwap_max_gap_pct)
        if bounce_confirm_pct is not None:
            self._bounce_confirm_pct = max(0.0, float(bounce_confirm_pct))
        if bounce_confirm_window_sec is not None:
            self._bounce_confirm_window_sec = max(0, int(bounce_confirm_window_sec))
        if bounce_min_recent_60s_pct is not None:
            self._bounce_min_recent_60s_pct = float(bounce_min_recent_60s_pct)

    # ── 외부 데이터 주입 ─────────────────────────────

    def update_prev_close(self, stock_code: str, prev_close: float) -> None:
        if prev_close > 0:
            self._prev_close[stock_code] = float(prev_close)

    def update_day_avg_volume(self, stock_code: str, avg_volume: int) -> None:
        if avg_volume > 0:
            self._day_avg_volume[stock_code] = int(avg_volume)

    def update_day_open(self, stock_code: str, open_price: float) -> None:
        """당일 시가 주입. 엔진의 _daily_open_cache와 동기화."""
        if open_price > 0:
            self._day_open[stock_code] = float(open_price)

    def update_prev_day_volume(self, stock_code: str, volume: int) -> None:
        """전일 거래량 주입. 장전 재료 급등 종목 식별에 사용."""
        if volume > 0:
            self._prev_day_volume[stock_code] = int(volume)

    def update_minute_candles(self, stock_code: str, candles_newest_first: list) -> None:
        """엔진의 1분봉 리스트(최신 인덱스 0) 참조 저장. 5분봉 추세 게이트용."""
        if candles_newest_first:
            # 최근 30분만 유지 (5분봉 6개 분량)
            self._minute_candles[stock_code] = candles_newest_first[:30]

    def _is_range_bottom_candidate(self, stock_code: str, current_price: float) -> bool:
        """range_bottom_entry 신호 후보인지 사전 체크 (게이트 우회 판단용).

        evaluate() 본 평가 루틴(아래 line ~573)의 is_range_bottom 조건과 동일.
        눌림목 후보 종목은 정의상 직전 봉이 음봉/횡보이므로 5분봉 상승 추세 게이트와 모순 —
        후보면 게이트를 skip한다.
        """
        window = self._tick_windows.get(stock_code)
        if window is None:
            return False
        range_width = window.range_width_pct()
        position = window.price_position_in_range()
        range_high = window.range_high()
        return (
            range_width >= RANGE_MIN_WIDTH_PCT
            and position <= self._range_bottom_threshold
            and range_high > current_price * 1.002
        )

    def _check_range_bottom_macro_gates(self, stock_code: str, current_price: float) -> str | None:
        """range_bottom_entry 신호의 차트 패턴 기반 매크로 게이트.

        마이크로 호가 레인지(60초)의 하단을 보는 range_bottom_entry 가 일중 고점
        직후 distribution top 부근을 "하단" 으로 오인하는 것을 방지. 마하세븐
        "1차 눌림 vs distribution top" 구분을 차트 패턴 3개로 근사:

        A. 직전 5분봉 2개 연속 음봉 — 매크로 추세 꺾임 ("꺾인 종목 대기")
        B. 매수 체결강도 약화 — 최근 15s 가 60s 평균의 70% 미만 (매수세 회복 안 함)
        C. 가격 추가 하락 — 최근 15s 변화 < -0.3% (바닥 안정화 안 함)

        1차 눌림이면 B/C 모두 통과 (매수세 회복 + 가격 안정화).
        distribution 면 어느 한쪽 이상 실패 (매도세 지속).

        Returns: 차단 사유 (str). 통과면 None.
        """
        # A. 5분봉 2개 연속 음봉 — 매크로 거시 추세
        candles = self._minute_candles.get(stock_code, [])
        n_required = RANGE_BOTTOM_BEARISH_CANDLES
        if len(candles) >= n_required * 5:
            recent = list(reversed(candles[: n_required * 5]))
            groups = [recent[i : i + 5] for i in range(0, n_required * 5, 5)]
            agg = []
            for g in groups:
                if len(g) == 5:
                    agg.append({"open": g[0].open, "close": g[-1].close})
            if len(agg) >= n_required and all(c["close"] < c["open"] for c in agg):
                closes_str = ",".join(str(int(c["close"])) for c in agg)
                return f"consec_bearish_5m({n_required}_bars closes={closes_str})"

        # B/C — tick window 기반 미시 패턴
        window = self._tick_windows.get(stock_code)
        if window is None or window.tick_count < 10:
            return None  # 데이터 부족 — 차단 안 함 (보수적, false-block 방지)

        # B. 매수 체결강도 회복 체크
        # 1차 눌림이면 바닥 부근에서 매수세 다시 들어오기 시작 → recent ≈ baseline
        # distribution 이면 매수세 점진 약화 → recent < baseline × 0.7
        recent_strength = window.avg_exec_strength(15.0)
        baseline_strength = window.avg_exec_strength()
        if baseline_strength > 0 and recent_strength < baseline_strength * RANGE_BOTTOM_STRENGTH_FADE_RATIO:
            return (
                f"strength_fading(recent_15s={recent_strength:.0f}<"
                f"baseline_60s×{RANGE_BOTTOM_STRENGTH_FADE_RATIO:.1f}="
                f"{baseline_strength * RANGE_BOTTOM_STRENGTH_FADE_RATIO:.0f})"
            )

        # C. 가격 추가 하락 체크 (price_change_rate 는 percent 단위 반환 — × 100 불필요)
        # 1차 눌림이면 바닥 부근 도달 후 횡보/안정화 → 최근 15s 변화 ~ 0%
        # distribution 이면 추가 하락 진행 → 최근 15s 변화 < -0.3%
        recent_change_pct = window.price_change_rate(15.0)
        if recent_change_pct < -RANGE_BOTTOM_RECENT_FALL_PCT:
            return f"still_falling(15s_change={recent_change_pct:.2f}%<-{RANGE_BOTTOM_RECENT_FALL_PCT:.1f}%)"

        # C2. 60초 추가 하락 체크 — 15s 윈도우는 완만한 칼날(60s에 걸친 -1%+ 하락, 매 15s는 ~-0.3%)을
        # 놓친다. 60s 누적 하락이 크면 1차 눌림이 아니라 추세 하락 중 → 차단.
        recent_change_60s = window.price_change_rate(60.0)
        if recent_change_60s < -RANGE_BOTTOM_RECENT_FALL_60S_PCT:
            return f"still_falling_60s(60s_change={recent_change_60s:.2f}%<-{RANGE_BOTTOM_RECENT_FALL_60S_PCT:.1f}%)"

        # D. 매수/매도 체결량 분리 — 매수세 회복 직접 측정 (마하세븐 "매수세 우위")
        # 1차 눌림이면 바닥 부근에서 매수 체결 비율 회복 (≥ 35%).
        # distribution 이면 매도 체결 우세 지속.
        buy_ratio = window.buy_volume_ratio(15.0)
        if buy_ratio is not None and buy_ratio < RANGE_BOTTOM_BUY_RATIO_MIN:
            return f"sell_dominated(buy_ratio_15s={buy_ratio:.2f}<min={RANGE_BOTTOM_BUY_RATIO_MIN:.2f})"

        # E. 호가 imbalance 시계열 추세 (마하세븐 "호가창 흐름의 지속성")
        # 단발이 아닌 최근 5개 스냅샷 평균으로 매도세 *지속성* 판정.
        ob_history = self._orderbook_history.get(stock_code)
        if ob_history and len(ob_history) >= 5:
            recent_5 = list(ob_history)[-5:]
            avg_imbalance = sum(s.imbalance_ratio(depth=2) for s in recent_5) / 5
            if avg_imbalance < RANGE_BOTTOM_OB_TREND_MIN:
                return (
                    f"sell_pressure_sustained(imbalance_5s_avg={avg_imbalance:.2f}<min={RANGE_BOTTOM_OB_TREND_MIN:.2f})"
                )

        # F. 매수 1단 호가 잔량 두께 (마하세븐 "지지선 강도")
        # 매수 1단 잔량이 매도 1단의 50% 미만이면 매도 압력 우세, 지지선 약함.
        ob = self._orderbooks.get(stock_code)
        if ob is not None and ob.ask_qtys[0] > 0:
            bid_wall_ratio = ob.bid_qtys[0] / ob.ask_qtys[0]
            if bid_wall_ratio < RANGE_BOTTOM_BID_WALL_RATIO_MIN:
                return (
                    f"thin_bid_wall(bid1={ob.bid_qtys[0]}/ask1={ob.ask_qtys[0]}="
                    f"{bid_wall_ratio:.2f}<{RANGE_BOTTOM_BID_WALL_RATIO_MIN:.2f})"
                )

        return None

    def _check_5m_uptrend(self, stock_code: str) -> tuple[bool, str]:
        """5분봉 거시 추세 게이트 (마하세븐 원칙 + 눌림목 호환).

        옵션 B+D 결합 (2026-04-27 재설계):
          - B: 직전 3개 5분봉이 모두 음봉이면 차단 (하락 가속)
          - D: 직전 3개 5분봉의 종가가 strictly decreasing이면 차단 (거시 우하향)
          - 그 외 통과 — 눌림목 진입(1~2봉 음봉, 마지막 회복)은 허용

        선행 조건: 1분봉 15개 이상(=5분봉 3개) 확보.
        """
        candles = self._minute_candles.get(stock_code, [])
        if len(candles) < 15:
            return False, f"minutes={len(candles)}<15_insufficient"
        # candles 는 최신 먼저 (index 0이 현재분). 오래된 순으로 정렬 후 최근 15분 추출
        recent15 = list(reversed(candles[:15]))  # 오래된 순 15개
        # 5개씩 3그룹으로 묶어 5분봉 3개로 집계 (agg_5m[0]=oldest, agg_5m[2]=newest)
        groups = [recent15[i : i + 5] for i in range(0, 15, 5)]
        agg_5m: list[dict] = []
        for g in groups:
            if len(g) < 5:
                continue
            agg_5m.append(
                {
                    "open": g[0].open,
                    "close": g[-1].close,
                    "high": max(c.high for c in g),
                    "low": min(c.low for c in g),
                }
            )
        if len(agg_5m) < 3:
            return False, f"aggregated_5m={len(agg_5m)}<3"

        closes = [c["close"] for c in agg_5m]
        bearish_count = sum(1 for c in agg_5m if c["close"] < c["open"])

        # B: 3봉 모두 음봉 — 명백한 하락 가속
        if bearish_count == 3:
            return False, (f"5m_all_bearish(closes={int(closes[0])},{int(closes[1])},{int(closes[2])})")

        # D: 종가 strictly decreasing — 거시 우하향
        if closes[0] > closes[1] > closes[2]:
            return False, (f"5m_decreasing_close({int(closes[0])}>{int(closes[1])}>{int(closes[2])})")

        return True, "ok"

    # ── 이벤트 주입 ───────────────────────────────────

    def on_tick(self, stock_code: str, parsed: dict) -> None:
        # 당일 날짜 변경되면 intraday VWAP 리셋
        today = datetime.now(KST).strftime("%Y-%m-%d")
        if today != self._intraday_reset_date:
            self._intraday_cum_value.clear()
            self._intraday_cum_volume.clear()
            self._intraday_reset_date = today

        window = self._tick_windows.setdefault(stock_code, TickWindow(window_sec=60.0))
        tick = window.add_tick(parsed)
        if tick and tick.price > self._day_high.get(stock_code, 0):
            # 고가 갱신 — 새 파동 시작. 이전 눌림 카운터 리셋 (1파 판정용)
            self._day_high[stock_code] = tick.price
            self._day_high_last_update_ts[stock_code] = tick.ts
            self._pullback_attempts_since_high[stock_code] = 0
        # 당일 시가 미설정 시 첫 유효 틱을 근사값으로 사용 (engine이 정확 시가 주입 시 override)
        if tick and stock_code not in self._day_open and tick.price > 0:
            self._day_open[stock_code] = float(tick.price)
        if tick and tick.volume > 0 and tick.trade_value > 0:
            self._intraday_cum_value[stock_code] = self._intraday_cum_value.get(stock_code, 0.0) + tick.trade_value
            self._intraday_cum_volume[stock_code] = self._intraday_cum_volume.get(stock_code, 0) + tick.volume

    def intraday_vwap(self, stock_code: str) -> float:
        """장 시작부터 누적된 당일 VWAP. 데이터 없으면 0.0."""
        vol = self._intraday_cum_volume.get(stock_code, 0)
        if vol <= 0:
            return 0.0
        return self._intraday_cum_value.get(stock_code, 0.0) / vol

    def reset_intraday_vwap(self) -> None:
        """일일 리셋 (엔진 daily reset 훅에서 호출)."""
        self._intraday_cum_value.clear()
        self._intraday_cum_volume.clear()
        self._intraday_reset_date = ""

    def on_orderbook(self, stock_code: str, parsed: dict) -> None:
        from app.worker.trading.strategy._shared.tick.orderbook import parse_orderbook

        snapshot = parse_orderbook(parsed)
        if snapshot is not None:
            self._orderbooks[stock_code] = snapshot
            # 시계열 deque 에도 push (maxlen=20 ≈ 10s 분량 — 호가 갱신 주기 ~0.5s 가정)
            history = self._orderbook_history.get(stock_code)
            if history is None:
                history = deque(maxlen=ORDERBOOK_HISTORY_MAXLEN)
                self._orderbook_history[stock_code] = history
            history.append(snapshot)

    def reset(self, stock_code: str) -> None:
        """웹소켓 재연결 시 호출 — 해당 종목 상태 플러시."""
        if stock_code in self._tick_windows:
            self._tick_windows[stock_code].clear()
        self._orderbooks.pop(stock_code, None)
        self._orderbook_history.pop(stock_code, None)

    def is_blacklisted(self, stock_code: str, now: datetime | None = None) -> bool:
        """현재 시점 기준 블랙리스트 활성 여부."""
        now = now or datetime.now(KST)
        bl_until = self._blacklist.get(stock_code)
        return bl_until is not None and now < bl_until

    def is_in_lunch_pause(self, now: datetime | None = None) -> bool:
        """현재(또는 주어진) 시각이 점심 진입 일시정지 구간인지.

        호가 폴링 등 진입 외 로직이 "이 시간엔 어차피 진입 안 함"을 판단해
        불필요한 작업을 건너뛰도록 노출한 public 조회 메서드.
        """
        ref = now or datetime.now(KST)
        hhmm = ref.hour * 100 + ref.minute
        return _is_in_lunch_pause(hhmm, self._lunch_pause_start_hhmm, self._lunch_pause_end_hhmm)

    def is_after_max_entry(self, now: datetime | None = None) -> bool:
        """현재(또는 주어진) 시각이 오전 진입창 마감(max_entry_hhmm) 이후인지.

        scalping_vwap 같은 오전 한정 전략에서 호가 폴링·스크리닝 등 진입 평가
        부수 작업을 일찍 멈추기 위한 public 조회. max_entry_hhmm=0(비활성)이면
        항상 False — 종일 진입 가능한 전략에는 영향 없다.
        """
        ref = now or datetime.now(KST)
        hhmm = ref.hour * 100 + ref.minute
        return _is_after_morning(hhmm, self._max_entry_hhmm)

    def is_in_open_warmup(self, now: datetime | None = None) -> bool:
        """시초가 후 추세 게이트 warmup 구간(KST 09:00 + N분) 여부.

        day/5min_downtrend·strength_low·below_vwap 게이트는 분봉·VWAP·체결강도 baseline이
        쌓이기 전엔 헛발동(09:00~09:30 [GE] cf.py 검증: 막은 틱 시뮬 +0.18~+0.83%/건).
        이 구간엔 호출부에서 해당 게이트를 skip한다. `trend_gate_warmup_min`=0이면 항상 False.
        """
        if self._trend_gate_warmup_min <= 0:
            return False
        ref = now or datetime.now(KST)
        minutes_since_open = (ref.hour - 9) * 60 + ref.minute  # KST 시초가 09:00 기준
        return 0 <= minutes_since_open < self._trend_gate_warmup_min

    def blacklist_snapshot(self) -> list[dict]:
        """활성 블랙리스트 종목 목록 (UI/모니터링용). expires_at은 ISO 문자열."""
        now = datetime.now(KST)
        result: list[dict] = []
        for code, until in self._blacklist.items():
            if until > now:
                remaining = (until - now).total_seconds()
                kind = self._blacklist_reasons.get(code, "unknown")
                result.append(
                    {
                        "stock_code": code,
                        "expires_at": until.isoformat(),
                        "kind": kind,
                        "remaining_sec": int(remaining),
                    }
                )
        result.sort(key=lambda x: x["stock_code"])
        return result

    # ── 평가 ──────────────────────────────────────────

    def evaluate(self, stock_code: str) -> SignalEvent | None:
        """신호 평가. 통과 시 SignalEvent, 탈락 시 None."""
        result, _, _ = self.evaluate_with_reason(stock_code)
        return result

    def evaluate_with_reason(self, stock_code: str) -> tuple[SignalEvent | None, str, dict | None]:
        """신호 평가 + 탈락 사유 + 피처 반환. (SignalEvent|None, reason_str, details|None).

        details 는 near-miss shadow capture 용. details 가 None 인 경우는 early reject
        (틱 없음, 블랙리스트 등 피처 집계 전 단계). range 계산 이후 탈락은 details 포함.
        """
        now = datetime.now(KST)

        # 점심시간 진입 일시정지 — 종목 무관 게이트 (저유동·저변동성 구간 신규 진입 차단).
        # 보유 포지션 청산은 TickExitRules 가 별도 담당하므로 영향 없음.
        now_hhmm = now.hour * 100 + now.minute
        if _is_in_lunch_pause(now_hhmm, self._lunch_pause_start_hhmm, self._lunch_pause_end_hhmm):
            return (
                None,
                (f"lunch_pause(now={now_hhmm}, window={self._lunch_pause_start_hhmm}~{self._lunch_pause_end_hhmm})"),
                None,
            )

        # 진입창 마감 — 종목 무관 게이트 (오전 한정 전략용). max_entry_hhmm=0이면 비활성.
        # 보유 청산은 TickExitRules 별도 담당이라 영향 없음(lunch_pause와 동일 성질).
        if _is_after_morning(now_hhmm, self._max_entry_hhmm):
            return None, f"after_morning(now={now_hhmm}>=max={self._max_entry_hhmm})", None

        # 블랙리스트 체크 — 가망 없는 종목 평가 자체 스킵
        bl_until = self._blacklist.get(stock_code)
        if bl_until and now < bl_until:
            kind = self._blacklist_reasons.get(stock_code, "unknown")
            return None, f"blacklisted(kind={kind}, 해제={bl_until.strftime('%H:%M:%S')})", None

        # 쿨다운 체크
        last = self._last_signal_ts.get(stock_code)
        if last and now - last < timedelta(seconds=SIGNAL_COOLDOWN_SEC):
            elapsed = (now - last).total_seconds()
            return None, f"signal_cooldown(elapsed={elapsed:.0f}s<min={SIGNAL_COOLDOWN_SEC:.0f}s)", None

        window = self._tick_windows.get(stock_code)
        if not window or window.tick_count == 0:
            return None, "no_ticks", None

        current_price = window.latest_price()
        if current_price <= 0:
            return None, "invalid_price", None

        # ── bounce-confirmation 대기 진행 ──────────────────────
        # 신호 확정 후 등록된 대기건을 매 tick 진행한다: 저점(anchor) 추적 →
        # +bounce_confirm_pct 회복 시 진입(여기서 emit) / window 만료 시 skip.
        # 진입 조건 재평가보다 먼저 처리한다(회복이 range_bottom 조건을 깨므로
        # 조건 게이트 뒤에 두면 영원히 확인 안 됨). bounce 비활성이면 dict 비어 무동작.
        pend = self._bounce_pending.get(stock_code)
        if pend is not None:
            if current_price < pend["anchor_min"]:
                pend["anchor_min"] = current_price
            anchor = pend["anchor_min"]
            if current_price >= anchor * (1 + self._bounce_confirm_pct):
                # 모멘텀 가드: 저점+pct 회복했어도 최근 60초 추세가 음수면(=떨어지는
                # 칼날의 데드캣 반등) 진입 보류하고 대기 유지. 추세가 flat/up 으로 돌거나
                # window 만료될 때까지 기다린다. 가드 비활성(None)이면 즉시 통과.
                recent_60s = window.price_change_rate(60.0)
                if self._bounce_min_recent_60s_pct is not None and recent_60s < self._bounce_min_recent_60s_pct:
                    return (
                        None,
                        (
                            f"bounce_waiting(momentum recent60s={recent_60s:.2f}%"
                            f"<min={self._bounce_min_recent_60s_pct:.2f}%)"
                        ),
                        pend["details"],
                    )
                del self._bounce_pending[stock_code]
                self._last_signal_ts[stock_code] = now
                det = pend["details"]
                det["bounce_anchor"] = int(anchor)
                det["bounce_recover_pct"] = round((current_price - anchor) / anchor, 4)
                det["recent_60s_pct"] = round(recent_60s, 3)
                sigs = pend["signals"]
                return (
                    SignalEvent(
                        ts=now,
                        stock_code=stock_code,
                        signals=sigs,
                        score=len(sigs) / 4.0,
                        price=current_price,
                        details=det,
                    ),
                    "approved",
                    det,
                )
            if (now - pend["start_ts"]).total_seconds() >= self._bounce_confirm_window_sec:
                del self._bounce_pending[stock_code]
                return (
                    None,
                    f"bounce_expired(no+{self._bounce_confirm_pct * 100:.1f}% in {self._bounce_confirm_window_sec}s)",
                    pend["details"],
                )
            need = int(anchor * (1 + self._bounce_confirm_pct))
            return None, f"bounce_waiting(anchor={int(anchor)} need={need})", pend["details"]

        # 0-a. 저가주 차단 (호가단위 비율 큰 종목 — 슬리피지 누적으로 net 기댓값 음수)
        # 매수가 저가주를 5분간 평가에서 배제 → 가격 회복 시 자동 재평가.
        if self._min_price > 0 and current_price < self._min_price:
            self._blacklist[stock_code] = now + timedelta(minutes=self._blacklist_ttl_min["low_price"])
            self._blacklist_reasons[stock_code] = "low_price"
            return None, f"low_price(price={current_price}<min={self._min_price})", None

        # 0-b. 실시간 유동성 — 60초 동안 N틱 미만이면 호가 갱신 멈춘 종목으로 간주.
        # 신호 측정(exec_strength, imbalance) 노이즈가 커서 가짜 신호 위험.
        # 짧게 1분 블랙리스트 → 다시 활성화되면 자동 재평가.
        if self._min_tick_rate_per_min > 0:
            tick_rate = window.tick_count_last(TICK_RATE_WINDOW_SEC)
            if tick_rate < self._min_tick_rate_per_min:
                self._blacklist[stock_code] = now + timedelta(minutes=self._blacklist_ttl_min["low_tick_rate"])
                self._blacklist_reasons[stock_code] = "low_tick_rate"
                return None, f"low_tick_rate(60s={tick_rate}<min={self._min_tick_rate_per_min})", None

        # ── 스크리닝 사전 게이트 (3대 원칙) ──────────────────

        # 1. 우상향 추세 — 전일 대비 최소 상승률
        prev_close = self._prev_close.get(stock_code, 0.0)
        if prev_close <= 0:
            return None, "no_prev_close", None
        change_pct = (current_price - prev_close) / prev_close * 100.0
        if change_pct < self._min_change_pct:
            # 하락 중이거나 기준 대비 큰 차이 → 5분 블랙리스트
            if change_pct < 0:
                self._blacklist[stock_code] = now + timedelta(minutes=self._blacklist_ttl_min["change_low"])
                self._blacklist_reasons[stock_code] = "change_low"
            return None, f"change_low({change_pct:+.1f}%<min={self._min_change_pct}%)", None
        # 상한가 근접 차단 — 한국 ±30% 제한에서 임계값 이상 상승한 종목은
        # 당일매매 추가 상승 여력이 사라져 기대값 음수. 당일 장마감까지 블랙리스트.
        if change_pct >= self._max_change_pct:
            end_of_day = now.replace(hour=15, minute=30, second=0, microsecond=0)
            if end_of_day <= now:
                end_of_day = now + timedelta(hours=1)
            self._blacklist[stock_code] = end_of_day
            self._blacklist_reasons[stock_code] = "near_upper_limit"
            return None, f"near_upper_limit({change_pct:+.1f}%>=max={self._max_change_pct}%)", None

        # 1-2. 당일 고가/시가 이중 이탈 — intraday 하락 추세 차단
        # 둘 다 만족해야 차단(AND). 하나만 위반이면 "눌림목" 으로 간주하고 통과.
        day_high = self._day_high.get(stock_code, 0)
        day_open = self._day_open.get(stock_code, 0.0)
        if not self.is_in_open_warmup(now) and day_high > 0 and day_open > 0:
            drop_from_high = (current_price - day_high) / day_high  # 음수 = 하락
            drop_from_open = (current_price - day_open) / day_open
            if drop_from_high <= self._day_drop_from_high_pct and drop_from_open <= self._day_drop_from_open_pct:
                return (
                    None,
                    (
                        f"day_downtrend("
                        f"from_high={drop_from_high * 100:.2f}%<={self._day_drop_from_high_pct * 100:.1f}%, "
                        f"from_open={drop_from_open * 100:.2f}%<={self._day_drop_from_open_pct * 100:.1f}%)"
                    ),
                    None,
                )
            # 1-2-a. 떨어지는 칼날 단독 게이트 — drop_from_high 만 너무 크게 빠지면
            # day_open 위에 있어도 차단. 갭상승 후 장시간 지속 하락(distribution top)
            # 패턴은 시가 위라는 이유로 위 AND 게이트를 통과해 같은 칼날에 반복 진입하는
            # 사고가 있었다 (2026-05-15 휴림로봇 -10.48% from high, 3회 손절).
            if self._max_drop_from_high_single_pct < 0 and drop_from_high <= self._max_drop_from_high_single_pct:
                return (
                    None,
                    (
                        f"falling_knife("
                        f"from_high={drop_from_high * 100:.2f}%<={self._max_drop_from_high_single_pct * 100:.1f}%)"
                    ),
                    None,
                )

        # 1-3. Gap 1 — 대장주 판정 (당일 고가가 전일 종가 대비 충분히 상승했는가)
        # 마하세븐: "시장 주도 대장주만". 오늘 +N% 이상 피크를 찍은 종목만 단타 대상.
        if day_high > 0 and prev_close > 0:
            day_high_change = (day_high - prev_close) / prev_close
            if day_high_change < self._min_day_high_change_pct:
                return (
                    None,
                    (
                        f"not_market_leader("
                        f"day_high_change={day_high_change * 100:.2f}%<min={self._min_day_high_change_pct * 100:.1f}%)"
                    ),
                    None,
                )

        # 1-4. Gap 3 — 장전 재료 급등 종목 배제 (전일 비활성 종목 제외)
        # 마하세븐: "기존에 분석된 종목만". 전일 거래량이 일평균의 N% 미만이면
        # "잠자던 종목이 당일 새 재료로 깨어남" → 분석 불확실성 높아 배제.
        prev_vol = self._prev_day_volume.get(stock_code, 0)
        day_avg_for_active = self._day_avg_volume.get(stock_code, 0)
        if prev_vol > 0 and day_avg_for_active > 0:
            active_ratio = prev_vol / day_avg_for_active
            if active_ratio < self._inactive_prev_day_ratio:
                return (
                    None,
                    (
                        f"inactive_prev_day("
                        f"ratio={active_ratio * 100:.1f}%<min={self._inactive_prev_day_ratio * 100:.1f}%_of_20d_avg)"
                    ),
                    None,
                )

        # 1-5. 5분봉 상승 추세 확인 (마하세븐: "5분봉 차트로 추세 확인")
        # 장 시작 15분 미만(5분봉 3개 확보 전)은 엄격히 차단.
        # 단, range_bottom_entry(눌림목) 후보면 게이트 자체를 skip — 신호 정의와 모순되기 때문.
        # 어차피 range_bottom 아니면 line ~582에서 no_range_bottom으로 차단되므로 진입 안전.
        if not self.is_in_open_warmup(now) and not self._is_range_bottom_candidate(stock_code, current_price):
            ok_5m, fail_5m = self._check_5m_uptrend(stock_code)
            if not ok_5m:
                return None, f"5min_downtrend({fail_5m})", None

        # 2. 추적 매수세 — 체결강도
        avg_strength = window.avg_exec_strength()
        if not self.is_in_open_warmup(now) and avg_strength < self._min_exec_strength:
            # 기준 대비 크게 미달 → 3분 블랙리스트
            if avg_strength < self._min_exec_strength * 0.7:
                self._blacklist[stock_code] = now + timedelta(minutes=self._blacklist_ttl_min["strength_very_low"])
                self._blacklist_reasons[stock_code] = "strength_very_low"
            return None, f"strength_low({avg_strength:.0f}<min={self._min_exec_strength:.0f})", None

        # 3. 거래량 급증
        day_avg = self._day_avg_volume.get(stock_code, 0)
        if day_avg > 0:
            window_vol = window.volume_sum()
            threshold = int(day_avg * self._min_volume_ratio)
            if window_vol < threshold:
                ratio_pct = self._min_volume_ratio * 100
                return (
                    None,
                    (f"volume_low(vol={window_vol}<min={threshold} ratio={ratio_pct:.2f}%_of_day_avg={day_avg})"),
                    None,
                )

        # 4. 당일 추세 게이트 — 당일 누적 VWAP 이탈 차단
        # 60초 윈도우 VWAP은 가격을 빠르게 따라잡아 지속 하락장에서도 차단 못함.
        # 장 시작부터 누적된 intraday VWAP은 하락 추세에서 "위에" 머물러 차단 정확.
        # 누적 데이터 없으면(엔진 초기/장중 재시작) 60초 윈도우 VWAP으로 폴백.
        day_vwap = self.intraday_vwap(stock_code)
        window_vwap = window.vwap()
        eff_vwap = day_vwap if day_vwap > 0 else window_vwap
        vwap_source = "day" if day_vwap > 0 else "60s"
        if (
            not self.is_in_open_warmup(now)
            and eff_vwap > 0
            and current_price < eff_vwap * (1 - self._vwap_drop_block_pct)
        ):
            drop = (eff_vwap - current_price) / eff_vwap * 100
            return None, f"below_vwap_{vwap_source}(price={current_price}<vwap={int(eff_vwap)} -{drop:.2f}%)", None
        recent_change = window.price_change_rate(60.0)

        matched: list[str] = []
        details: dict = {
            "change_pct": round(change_pct, 3),
            "exec_strength": round(avg_strength, 1),
            "vwap_day": int(day_vwap) if day_vwap > 0 else 0,
            "vwap_60s": int(window_vwap) if window_vwap > 0 else 0,
            "recent_60s_pct": round(recent_change, 3),
        }

        # 1. 호가 불균형 ------------------------------------------
        ob = self._orderbooks.get(stock_code)
        if ob and (now - ob.ts) < timedelta(seconds=2.0):
            ratio = ob.imbalance_ratio(depth=IMBALANCE_DEPTH)
            details["imbalance_ratio"] = round(ratio, 3)
            if ratio >= IMBALANCE_RATIO_THRESHOLD:
                matched.append("orderbook_imbalance")

        # 2. 체결 임펄스 -------------------------------------------
        recent_count = window.tick_count_last(IMPULSE_TICK_WINDOW_SEC)
        baseline_count = window.tick_count_last(IMPULSE_BASELINE_WINDOW_SEC)
        baseline_per_sec = (baseline_count - recent_count) / max(
            IMPULSE_BASELINE_WINDOW_SEC - IMPULSE_TICK_WINDOW_SEC, 0.1
        )
        details["tick_rate_now"] = recent_count
        details["tick_rate_baseline"] = round(baseline_per_sec, 2)
        # 워밍업 안전장치: baseline 윈도우에 충분한 틱이 쌓이기 전에는
        # impulse 판정을 하지 않는다 (엔진 시작 직후 가짜 burst 방지).
        if baseline_count >= WARMUP_MIN_TICKS:
            if baseline_per_sec > 0 and recent_count >= baseline_per_sec * IMPULSE_MULTIPLIER:
                matched.append("tick_impulse")

        # 3. 거래량 스파이크 ---------------------------------------
        day_avg = self._day_avg_volume.get(stock_code, 0)
        recent_vol = window.volume_sum(VOLUME_SPIKE_WINDOW_SEC)
        details["volume_1s"] = recent_vol
        if day_avg > 0 and recent_vol >= day_avg * VOLUME_SPIKE_RATIO:
            matched.append("volume_spike")

        # 4. 체결강도 급등 (수급 급변 감지) ────────────────────
        # 최근 1초 체결강도가 직전 5초 평균 대비 1.5배 이상 급등 + 절대값 150+
        strength_now = window.avg_exec_strength(1.0)
        strength_base = window.avg_exec_strength(5.0)
        details["strength_now"] = round(strength_now, 1)
        if (
            strength_base > 0
            and strength_now >= strength_base * STRENGTH_SURGE_RATIO
            and strength_now >= STRENGTH_SURGE_MIN
        ):
            matched.append("strength_surge")

        # ── 필수 신호: 레인지 하단 진입 — 급등 후 눌림목 (마하세븐 핵심)
        range_width = window.range_width_pct()
        position = window.price_position_in_range()
        range_high = window.range_high()
        details["range_width_pct"] = round(range_width, 3)
        details["range_position"] = round(position, 3)
        # 매크로 컨텍스트 게이트 — 마이크로 호가 레인지 하단 조건이 만족돼도
        # 일중 고점 직후 / 누적 +5%↑ / 5분봉 연속 음봉 영역에선 신호 차단.
        macro_block = self._check_range_bottom_macro_gates(stock_code, current_price)
        is_range_bottom = (
            range_width >= RANGE_MIN_WIDTH_PCT
            and position <= self._range_bottom_threshold
            and range_high > current_price * 1.002
            and macro_block is None
        )
        if is_range_bottom:
            matched.append("range_bottom_entry")

        # range_bottom 실패 사유 (양 entry_mode 공통). is_range_bottom 이면 빈 리스트.
        range_fails: list[str] = []
        if range_width < RANGE_MIN_WIDTH_PCT:
            range_fails.append(f"width={range_width:.2f}%<min={RANGE_MIN_WIDTH_PCT}%")
        if position > self._range_bottom_threshold:
            range_fails.append(f"pos={position:.2f}>max={self._range_bottom_threshold}")
        if range_high <= current_price * 1.002:
            range_fails.append(f"no_upside(high={range_high}<=price×1.002={int(current_price * 1.002)})")
        if macro_block:
            range_fails.append(f"macro_gate({macro_block})")

        # ── 진입 판정 — entry_mode 에 따라 분기 ──────────────
        if self._entry_mode == "range_and_vwap":
            # 레인지 하단 AND 당일 VWAP 근처/이하 (둘 다 필수, 확인신호 불요).
            # 하한 이탈(VWAP -0.8%↓)은 위 below_vwap 게이트가 이미 차단하므로 모순 없음.
            # day VWAP만 사용(백테스트 vwap_day_gap 정의와 일치).
            is_vwap_ok = False
            if day_vwap > 0:
                vwap_day_gap = (current_price - day_vwap) / day_vwap
                details["vwap_day_gap"] = round(vwap_day_gap, 4)
                if vwap_day_gap <= self._vwap_max_gap_pct:
                    is_vwap_ok = True
                    matched.append("vwap_reversion_entry")
            if not (is_range_bottom and is_vwap_ok):
                fails = list(range_fails)
                if not is_vwap_ok:
                    fails.append(
                        "no_day_vwap"
                        if day_vwap <= 0
                        else f"vwap_gap={details['vwap_day_gap']:.4f}>max={self._vwap_max_gap_pct}"
                    )
                return None, "no_entry(" + " ".join(fails) + ")", details
        else:
            # multi_signal (기본): 레인지 하단 + 확인 신호 ≥1개.
            if not is_range_bottom:
                return None, "no_range_bottom(" + " ".join(range_fails) + ")", details
            confirm_signals = [s for s in matched if s != "range_bottom_entry"]
            if not confirm_signals:
                return None, "no_confirm_signal(need≥1_of[imbalance,impulse,volume,strength])", details

        # Gap 2 — 1파 판정: 고가 갱신 이후 눌림 N회까지만 허용.
        # 그 이상은 "돌파 실패 → 추세 전환" 간주하고 차단.
        pullback_count = self._pullback_attempts_since_high.get(stock_code, 0)
        if pullback_count >= self._max_pullback_attempts_per_wave:
            return (
                None,
                (
                    f"second_pullback("
                    f"attempts={pullback_count}>=max={self._max_pullback_attempts_per_wave}"
                    f" since_high_update)"
                ),
                details,
            )
        self._pullback_attempts_since_high[stock_code] = pullback_count + 1

        # bounce-confirmation 활성 시: 즉시 진입 대신 대기 등록(저점+pct 회복 시 위 블록에서 진입).
        if self._bounce_confirm_pct > 0:
            self._bounce_pending[stock_code] = {
                "anchor_min": current_price,
                "start_ts": now,
                "signals": list(matched),
                "details": details,
            }
            return None, f"bounce_pending(anchor={int(current_price)})", details

        self._last_signal_ts[stock_code] = now
        return (
            SignalEvent(
                ts=now,
                stock_code=stock_code,
                signals=matched,
                score=len(matched) / 4.0,
                price=current_price,
                details=details,
            ),
            "approved",
            details,
        )
