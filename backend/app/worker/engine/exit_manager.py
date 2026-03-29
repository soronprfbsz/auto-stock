"""청산 관리 (ATR 기반 동적 손절/익절/트레일링 스탑/시간 초과) - AI 호출 없이 규칙 기반"""

from dataclasses import dataclass
from datetime import datetime, timezone

import structlog

logger = structlog.get_logger()


@dataclass
class ExitSignal:
    """청산 신호"""

    stock_code: str
    reason: str  # stop_loss | take_profit | trailing_stop | time_exit
    current_price: float
    target_price: float


class ExitManager:
    """규칙 기반 청산 관리"""

    def __init__(self, config: dict | None = None) -> None:
        cfg = config or {}
        self._sl_atr_mult: float = cfg.get("stop_loss_atr_multiplier", 1.5)
        self._tp_atr_mult: float = cfg.get("take_profit_atr_multiplier", 2.0)
        self._max_sl_pct: float = cfg.get("max_stop_loss_pct", -0.03)
        self._trailing_enabled: bool = cfg.get("trailing_stop_enabled", True)
        self._trailing_atr_mult: float = cfg.get("trailing_stop_atr_multiplier", 2.5)

        # 퍼센트 기반 익절 (스캘핑용, 0이면 비활성)
        self._tp_pct: float = cfg.get("take_profit_pct", 0.0)
        # 시간 초과 강제 청산 (분 단위, 0이면 비활성)
        self._max_hold_minutes: int = cfg.get("max_hold_minutes", 0)

        self._high_watermarks: dict[str, float] = {}
        self._entry_times: dict[str, datetime] = {}

    def record_entry(self, stock_code: str) -> None:
        """매수 시점 기록 (시간 초과 청산용)"""
        self._entry_times[stock_code] = datetime.now(timezone.utc)

    def check_exit(
        self,
        stock_code: str,
        current_price: float,
        buy_price: float,
        atr: float,
    ) -> ExitSignal | None:
        if atr <= 0 or buy_price <= 0:
            return None

        # 1. 시간 초과 강제 청산 (스캘핑용)
        if self._max_hold_minutes > 0 and stock_code in self._entry_times:
            elapsed = (datetime.now(timezone.utc) - self._entry_times[stock_code]).total_seconds()
            if elapsed >= self._max_hold_minutes * 60:
                logger.info(
                    "시간 초과 강제 청산",
                    stock_code=stock_code,
                    minutes=round(elapsed / 60, 1),
                    limit=self._max_hold_minutes,
                )
                return ExitSignal(
                    stock_code=stock_code,
                    reason="time_exit",
                    current_price=current_price,
                    target_price=current_price,
                )

        # 2. Stop loss (ATR-based, capped by max_stop_loss_pct)
        atr_stop_loss = buy_price - (atr * self._sl_atr_mult)
        pct_stop_loss = buy_price * (1 + self._max_sl_pct)
        stop_loss_price = max(atr_stop_loss, pct_stop_loss)
        if current_price <= stop_loss_price:
            logger.info("손절 신호", stock_code=stock_code, price=current_price, stop=stop_loss_price)
            return ExitSignal(
                stock_code=stock_code,
                reason="stop_loss",
                current_price=current_price,
                target_price=stop_loss_price,
            )

        # 3. Take profit — 퍼센트 기반 (스캘핑) 또는 ATR 기반
        if self._tp_pct > 0:
            pct_target = buy_price * (1 + self._tp_pct)
            if current_price >= pct_target:
                logger.info("퍼센트 익절", stock_code=stock_code, price=current_price, target=pct_target)
                return ExitSignal(
                    stock_code=stock_code,
                    reason="take_profit",
                    current_price=current_price,
                    target_price=pct_target,
                )
        else:
            take_profit_price = buy_price + (atr * self._tp_atr_mult)
            if current_price >= take_profit_price:
                logger.info("익절 신호", stock_code=stock_code, price=current_price, target=take_profit_price)
                return ExitSignal(
                    stock_code=stock_code,
                    reason="take_profit",
                    current_price=current_price,
                    target_price=take_profit_price,
                )

        # 4. Trailing stop
        if self._trailing_enabled and stock_code in self._high_watermarks:
            high = self._high_watermarks[stock_code]
            trailing_stop_price = high - (atr * self._trailing_atr_mult)
            if current_price <= trailing_stop_price and current_price > buy_price:
                logger.info("트레일링 스탑", stock_code=stock_code, price=current_price, high=high)
                return ExitSignal(
                    stock_code=stock_code,
                    reason="trailing_stop",
                    current_price=current_price,
                    target_price=trailing_stop_price,
                )

        return None

    def update_trailing(self, stock_code: str, current_price: float) -> None:
        current_high = self._high_watermarks.get(stock_code, 0)
        if current_price > current_high:
            self._high_watermarks[stock_code] = current_price

    def clear(self, stock_code: str) -> None:
        self._high_watermarks.pop(stock_code, None)
        self._entry_times.pop(stock_code, None)
