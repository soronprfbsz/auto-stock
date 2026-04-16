"""틱 기반 스캘핑 — 신호별 차등 exit 규칙."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta


@dataclass(slots=True)
class TickExitSignal:
    stock_code: str
    reason: str
    current_price: float
    target_price: float
    sell_ratio: float = 1.0


@dataclass(slots=True)
class _EntryState:
    signal_type: str
    buy_price: float
    entry_time: datetime
    timeout_sec: float
    tp_pct: float
    sl_pct: float


_SIGNAL_EXIT_PARAMS: dict[str, dict] = {
    "orderbook_imbalance": {"timeout_sec": 90, "tp_pct": 0.008, "sl_pct": -0.005},
    "tick_impulse": {"timeout_sec": 180, "tp_pct": 0.010, "sl_pct": -0.005},
    "volume_spike": {"timeout_sec": 180, "tp_pct": 0.010, "sl_pct": -0.005},
    "momentum_breakout": {"timeout_sec": 600, "tp_pct": 0.015, "sl_pct": -0.008},
    # 한봉호 스타일: 구간 하단 매수 → 상단 매도. TP 넓게, 타임아웃 짧게 (반복 매매)
    "range_bottom_entry": {"timeout_sec": 120, "tp_pct": 0.006, "sl_pct": -0.004},
    # 수급 급변: 체결강도 급등 순간 진입 → 빠른 익절
    "strength_surge": {"timeout_sec": 90, "tp_pct": 0.005, "sl_pct": -0.003},
}
_DEFAULT_PARAMS = {"timeout_sec": 120, "tp_pct": 0.008, "sl_pct": -0.005}


class TickExitRules:
    def __init__(self) -> None:
        self._entries: dict[str, _EntryState] = {}

    def register_entry(self, stock_code: str, primary_signal: str, buy_price: float, entry_time: datetime) -> None:
        params = _SIGNAL_EXIT_PARAMS.get(primary_signal, _DEFAULT_PARAMS)
        self._entries[stock_code] = _EntryState(
            signal_type=primary_signal, buy_price=buy_price, entry_time=entry_time, **params
        )

    def unregister(self, stock_code: str) -> None:
        self._entries.pop(stock_code, None)

    def check_exit(self, stock_code: str, current_price: float, now: datetime | None = None) -> TickExitSignal | None:
        state = self._entries.get(stock_code)
        if state is None:
            return None
        if now is None:
            from app.common.market.timezone import KST

            now = datetime.now(KST)

        pnl_pct = (current_price - state.buy_price) / state.buy_price if state.buy_price > 0 else 0.0
        elapsed = (now - state.entry_time).total_seconds()

        if pnl_pct <= state.sl_pct:
            return TickExitSignal(
                stock_code=stock_code,
                reason="tick_stop_loss",
                current_price=current_price,
                target_price=state.buy_price * (1 + state.sl_pct),
            )

        if pnl_pct > state.tp_pct:
            return TickExitSignal(
                stock_code=stock_code,
                reason="tick_take_profit",
                current_price=current_price,
                target_price=state.buy_price * (1 + state.tp_pct),
            )

        # 모멘텀 소멸 조기 탈출 (마하세븐: 1~2분 상승 못하면 손절)
        # 90초 경과 + 수익 0% 이하 = 상승 모멘텀 없음 → 현재가에 청산
        if elapsed >= 90 and pnl_pct <= 0:
            return TickExitSignal(
                stock_code=stock_code,
                reason="tick_no_momentum",
                current_price=current_price,
                target_price=current_price,
            )

        if elapsed >= state.timeout_sec:
            return TickExitSignal(
                stock_code=stock_code, reason="tick_time_exit", current_price=current_price, target_price=current_price
            )

        return None

    def reset_daily(self) -> None:
        self._entries.clear()
