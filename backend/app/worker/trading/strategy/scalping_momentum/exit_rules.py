"""MomentumExitManager — 고정손절/타임스톱/시그널exit/분할+트레일링 통합.

우선순위 (위가 우선):
    1. stop_loss (고정 -0.8%)
    2. time_exit (20분)
    3. signal_exit (거래량 소멸 / 캔들 역전 / RSI 급락)
    4. partial_exit / trailing (PartialExitManager 위임)

EOD 강제청산 / 지수 급락은 엔진 레벨에서 별도 처리 (상위 루프).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from app.worker.trading.exit import is_minutes_elapsed, seconds_since
from app.worker.trading.exit.schema import ExitRulesConfig
from app.worker.trading.strategy.scalping_momentum.partial_exit import (
    ExitSignal,
    PartialExitManager,
)


@dataclass
class SignalExitInputs:
    """signal_exit 판정에 필요한 최근 바/지표 스냅샷."""

    recent_volumes: Sequence[int]  # 최근 N봉 거래량 (오름차순)
    recent_opens: Sequence[float]
    recent_closes: Sequence[float]
    entry_volume: int  # 진입 시점 기준 거래량
    current_price: float
    vwap: float | None
    rsi: float | None


class MomentumExitManager:
    """scalping_momentum 전용 exit 결정."""

    def __init__(self, config: ExitRulesConfig, partial: PartialExitManager) -> None:
        self._cfg = config
        self._partial = partial

        # 고정 손절 (PM 스펙: -0.008)
        self._stop_loss_pct: float = config.stop_loss.pct if config.stop_loss.is_enabled else 0.0

        # 타임스톱 (minutes)
        self._max_hold_minutes: int = (
            config.max_hold.value if config.max_hold.is_enabled and config.max_hold.mode == "minutes" else 0
        )

        # signal_exit 파라미터 (custom 블록)
        sig = config.custom.get("signal_exit", {}) if isinstance(config.custom, dict) else {}
        self._sig_volume_dry_up_bars: int = int(sig.get("volume_dry_up_bars", 3))
        self._sig_volume_dry_up_ratio: float = float(sig.get("volume_dry_up_ratio", 0.5))
        self._sig_bearish_streak: int = int(sig.get("bearish_candle_streak", 2))
        self._sig_require_vwap_break: bool = bool(sig.get("require_vwap_break", True))
        self._sig_rsi_drop_below: float = float(sig.get("rsi_drop_below", 50.0))

    def check_exit(
        self,
        stock_code: str,
        current_price: float,
        buy_price: float,
        signal_inputs: SignalExitInputs | None = None,
    ) -> ExitSignal | None:
        """우선순위대로 첫 매칭 exit 신호 반환. 없으면 None."""
        if buy_price <= 0:
            return None

        entry_time = self._get_entry_time(stock_code)
        pnl_pct = (current_price - buy_price) / buy_price

        # 1. 고정 손절 (분할 stage 무관, 전량)
        if self._stop_loss_pct < 0 and pnl_pct <= self._stop_loss_pct:
            return ExitSignal(
                stock_code=stock_code,
                reason="stop_loss",
                sell_ratio=1.0,
                current_price=current_price,
                target_price=buy_price * (1 + self._stop_loss_pct),
            )

        # 2. 타임스톱
        if is_minutes_elapsed(entry_time, self._max_hold_minutes):
            elapsed = seconds_since(entry_time) or 0.0
            return ExitSignal(
                stock_code=stock_code,
                reason=f"time_exit:{round(elapsed / 60, 1)}m",
                sell_ratio=1.0,
                current_price=current_price,
                target_price=current_price,
            )

        # 3. signal_exit
        if signal_inputs is not None:
            sig = self._check_signal_exit(stock_code, signal_inputs)
            if sig is not None:
                return sig

        # 4. 분할 익절 / 트레일링 (PartialExitManager 위임)
        return self._partial.next_exit_signal(stock_code, current_price)

    def _check_signal_exit(self, stock_code: str, inputs: SignalExitInputs) -> ExitSignal | None:
        """거래량 소멸 / 캔들 역전 / RSI 급락."""
        # 거래량 소멸: 최근 N봉 모두 volume < entry_volume * ratio
        if self._sig_volume_dry_up_bars > 0 and inputs.entry_volume > 0:
            tail = inputs.recent_volumes[-self._sig_volume_dry_up_bars :]
            if len(tail) == self._sig_volume_dry_up_bars:
                threshold = inputs.entry_volume * self._sig_volume_dry_up_ratio
                if all(v < threshold for v in tail):
                    return ExitSignal(
                        stock_code=stock_code,
                        reason="signal_exit_volume_dryup",
                        sell_ratio=1.0,
                        current_price=inputs.current_price,
                        target_price=inputs.current_price,
                    )

        # 캔들 역전: 최근 N봉 음봉 AND 마지막 종가 < VWAP
        if self._sig_bearish_streak > 0:
            opens_tail = inputs.recent_opens[-self._sig_bearish_streak :]
            closes_tail = inputs.recent_closes[-self._sig_bearish_streak :]
            if len(closes_tail) == self._sig_bearish_streak and all(
                c < o for c, o in zip(closes_tail, opens_tail, strict=True)
            ):
                vwap_ok = not self._sig_require_vwap_break or (
                    inputs.vwap is not None and closes_tail[-1] < inputs.vwap
                )
                if vwap_ok:
                    return ExitSignal(
                        stock_code=stock_code,
                        reason="signal_exit_bearish",
                        sell_ratio=1.0,
                        current_price=inputs.current_price,
                        target_price=inputs.current_price,
                    )

        # RSI 급락
        if inputs.rsi is not None and inputs.rsi <= self._sig_rsi_drop_below:
            return ExitSignal(
                stock_code=stock_code,
                reason="signal_exit_rsi_drop",
                sell_ratio=1.0,
                current_price=inputs.current_price,
                target_price=inputs.current_price,
            )

        return None

    # ── 내부 헬퍼 ──

    def _get_entry_time(self, stock_code: str) -> datetime | None:
        # PartialExitManager 가 ExitStateMixin 을 상속하므로 entry_times 를 공유.
        return self._partial._get_entry_time(stock_code)  # noqa: SLF001
