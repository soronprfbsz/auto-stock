"""EntryRuleEvaluator — 8 AND 조건 평가.

architect 설계서 §4 의 9개 AND 조건 중 섹터 모멘텀(9번)은 PM G3 로 비활성.
평가 순서 그대로 유지하며 첫 실패 단계에서 즉시 반환한다.
실패 사유는 reason 필드에 단계 식별자로 남긴다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from app.worker.trading.strategy.scalping_momentum.config import EntryConfig
from app.worker.trading.strategy.scalping_momentum.session import SessionState


@dataclass
class EntryContext:
    """진입 평가에 필요한 종목별 스냅샷."""

    stock_code: str
    now: datetime
    current_price: float
    prev_close: float
    # 마지막 5분봉 (확정)
    last_candle_open: float
    last_candle_close: float
    # 지표
    vwap: float | None
    rsi: float | None
    ma5: float | None
    ma20: float | None
    ma60: float | None
    # 돌파 판정용
    day_high_before_last_bar: float
    prior_5d_high: float
    # 거래량
    volume_last_bar: int
    volume_avg_20bar: float | None
    # 섹터 (PM G3 로 None 허용)
    sector_etf_change_pct: float | None
    # 현재 세션
    session: SessionState


@dataclass
class EntryDecision:
    approved: bool
    reason: str  # 실패 단계 식별자 ("session_blocked", "bullish_close_fail" ...) 또는 "approved"
    matched_signals: list[str] = field(default_factory=list)


class EntryRuleEvaluator:
    """8 AND 조건 순차 평가. 임계값은 EntryConfig 에서 주입."""

    def __init__(self, entry_config: EntryConfig) -> None:
        self._cfg = entry_config

    def evaluate(self, ctx: EntryContext) -> EntryDecision:
        signals: list[str] = []

        # 1. 세션이 진입 허용이 아니면 즉시 거부 (EOD 포함)
        if not ctx.session.entry_allowed:
            return EntryDecision(False, "session_blocked", signals)
        signals.append("session_ok")

        # 2. 양봉 종가
        if self._cfg.require_bullish_close and ctx.last_candle_close <= ctx.last_candle_open:
            return EntryDecision(False, "not_bullish_close", signals)
        signals.append("bullish_close")

        # 3. RSI 50~70
        if ctx.rsi is None:
            return EntryDecision(False, "rsi_unavailable", signals)
        if not (self._cfg.rsi_min <= ctx.rsi <= self._cfg.rsi_max):
            return EntryDecision(False, "rsi_out_of_band", signals)
        signals.append("rsi_ok")

        # 4. 전일 대비 0.5%~5%
        if ctx.prev_close <= 0:
            return EntryDecision(False, "prev_close_invalid", signals)
        gain = (ctx.current_price - ctx.prev_close) / ctx.prev_close
        if not (self._cfg.prev_close_gain_min_pct <= gain <= self._cfg.prev_close_gain_max_pct):
            return EntryDecision(False, "prev_close_gain_out_of_band", signals)
        signals.append("prev_close_gain_ok")

        # 5. 정배열 MA5 > MA20 > MA60
        if self._cfg.require_ma_alignment:
            if ctx.ma5 is None or ctx.ma20 is None or ctx.ma60 is None:
                return EntryDecision(False, "ma_unavailable", signals)
            if not (ctx.ma5 > ctx.ma20 > ctx.ma60):
                return EntryDecision(False, "ma_not_aligned", signals)
        signals.append("ma_aligned")

        # 6. VWAP 위
        if self._cfg.require_above_vwap:
            if ctx.vwap is None or ctx.vwap <= 0:
                return EntryDecision(False, "vwap_unavailable", signals)
            if ctx.current_price <= ctx.vwap:
                return EntryDecision(False, "below_vwap", signals)
        signals.append("above_vwap")

        # 7. 돌파: 현재가 > max(prior_5d_high, day_high_before_last_bar)
        if self._cfg.require_breakout_high:
            resistance = max(ctx.prior_5d_high, ctx.day_high_before_last_bar)
            if resistance <= 0 or ctx.current_price <= resistance:
                return EntryDecision(False, "no_breakout", signals)
        signals.append("breakout")

        # 8. 세션 거래량: last_bar >= avg_20bar × session_multiplier
        if ctx.session.volume_multiplier is None:
            return EntryDecision(False, "session_volume_multiplier_missing", signals)
        if ctx.volume_avg_20bar is None or ctx.volume_avg_20bar <= 0:
            return EntryDecision(False, "volume_avg_unavailable", signals)
        required = ctx.volume_avg_20bar * ctx.session.volume_multiplier
        if ctx.volume_last_bar < required:
            return EntryDecision(False, "volume_below_session_threshold", signals)
        signals.append("volume_ok")

        # 9. 섹터 모멘텀 — PM G3 로 스킵. 향후 섹터 ETF 매핑 추가 시 재활성.
        # if self._cfg.sector_momentum_min_pct is not None: ...

        return EntryDecision(True, "approved", signals)
