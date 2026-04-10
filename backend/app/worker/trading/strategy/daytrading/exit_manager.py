"""데이트레이딩 청산 관리

손절: 고정 -2.2% / 빠른 실패 3분 / VWAP 이탈
익절: 1차 +2.5% 50% / 2차 +4.5% 전량 / 분할 후 VWAP·저점 이탈
강제 청산: 15:15~15:20
"""

from dataclasses import dataclass
from datetime import datetime, timezone

import structlog

from app.worker.trading.executor.risk_manager import calculate_net_profit
from app.worker.trading.exit import resolve_exit_config

logger = structlog.get_logger()


@dataclass
class DayExitSignal:
    stock_code: str
    reason: str  # stop_loss | fast_fail | vwap_exit | partial_tp | full_tp | post_partial_exit | force_exit
    current_price: float
    target_price: float
    sell_ratio: float = 1.0


class DayTradingExitManager:
    """데이트레이딩 전용 청산 관리자"""

    def __init__(self, config: dict | None = None) -> None:
        ec = resolve_exit_config(
            {"exit_rules": config} if config else None,
            strategy_type="daytrading",
        )

        self._stop_loss_pct: float = ec.stop_loss.pct
        self._fast_fail_minutes: int = ec.fast_fail.minutes if ec.fast_fail.is_enabled else 0
        levels = ec.partial_take_profit.levels
        self._tp1_pct: float = levels[0].pct if levels else 0.025
        self._tp1_ratio: float = levels[0].sell_ratio if levels else 0.5
        self._tp2_pct: float = ec.take_profit.pct
        self._atr_sl_mult: float = ec.stop_loss.atr_multiplier

        # 종목별 상태
        self._entry_times: dict[str, datetime] = {}
        self._entry_prices: dict[str, float] = {}
        self._partial_done: set[str] = set()
        self._recent_lows: dict[str, float] = {}  # 최근 3봉 저점 추적

    def record_entry(self, stock_code: str, buy_price: float) -> None:
        self._entry_times[stock_code] = datetime.now(timezone.utc)
        self._entry_prices[stock_code] = buy_price
        self._partial_done.discard(stock_code)
        self._recent_lows.pop(stock_code, None)

    def update_candle_low(self, stock_code: str, recent_candle_lows: list[float]) -> None:
        """최근 3봉 저점을 갱신한다 (분할 익절 후 청산용)."""
        if recent_candle_lows:
            self._recent_lows[stock_code] = min(recent_candle_lows[-3:])

    def check_exit(
        self,
        stock_code: str,
        current_price: float,
        buy_price: float,
        intraday_vwap: float = 0.0,
        atr: float = 0.0,
    ) -> DayExitSignal | None:
        if buy_price <= 0:
            return None

        pnl_pct = (current_price - buy_price) / buy_price

        # 1. 고정 손절 (ATR 손절과 좁은 쪽 적용)
        stop_price = buy_price * (1 + self._stop_loss_pct)
        if atr is not None and atr > 0 and self._atr_sl_mult > 0:
            atr_stop = buy_price - atr * self._atr_sl_mult
            stop_price = max(stop_price, atr_stop)  # 좁은 쪽 (높은 가격)
        if current_price <= stop_price:
            logger.info("데이트레이딩 손절", stock_code=stock_code, pnl=f"{pnl_pct:.2%}", strategy="daytrading")
            return DayExitSignal(
                stock_code=stock_code,
                reason="stop_loss",
                current_price=current_price,
                target_price=stop_price,
            )

        # 2. 빠른 실패: 진입 후 N분 내 OR 고가 재돌파 실패 (현재가 ≤ 매수가)
        if self._fast_fail_minutes > 0 and stock_code in self._entry_times:
            elapsed_sec = (datetime.now(timezone.utc) - self._entry_times[stock_code]).total_seconds()
            if elapsed_sec <= self._fast_fail_minutes * 60 and current_price <= buy_price:
                # 3분 이내에 매수가도 못 넘기면 실패
                if elapsed_sec >= self._fast_fail_minutes * 60:
                    logger.info(
                        "데이트레이딩 빠른 실패",
                        stock_code=stock_code,
                        elapsed=f"{elapsed_sec:.0f}s",
                        strategy="daytrading",
                    )
                    return DayExitSignal(
                        stock_code=stock_code,
                        reason="fast_fail",
                        current_price=current_price,
                        target_price=buy_price,
                    )
            # 정확히 3분 경과 시점에 매수가 이하면 청산
            if elapsed_sec >= self._fast_fail_minutes * 60 and current_price <= buy_price:
                logger.info(
                    "데이트레이딩 빠른 실패",
                    stock_code=stock_code,
                    elapsed=f"{elapsed_sec:.0f}s",
                    strategy="daytrading",
                )
                return DayExitSignal(
                    stock_code=stock_code,
                    reason="fast_fail",
                    current_price=current_price,
                    target_price=buy_price,
                )

        # 3. VWAP 이탈 손절 (VWAP 아래 + 직전 저점 이탈)
        if intraday_vwap > 0 and current_price < intraday_vwap:
            recent_low = self._recent_lows.get(stock_code)
            if recent_low and current_price < recent_low:
                logger.info(
                    "데이트레이딩 VWAP+저점 이탈",
                    stock_code=stock_code,
                    price=current_price,
                    vwap=intraday_vwap,
                    low=recent_low,
                    strategy="daytrading",
                )
                return DayExitSignal(
                    stock_code=stock_code,
                    reason="vwap_exit",
                    current_price=current_price,
                    target_price=intraday_vwap,
                )

        # 4. 1차 분할 익절 (+2.5% → 50%)
        if stock_code not in self._partial_done and pnl_pct >= self._tp1_pct:
            if self._has_net_profit(buy_price, current_price):
                self._partial_done.add(stock_code)
                logger.info("데이트레이딩 1차 익절", stock_code=stock_code, pnl=f"{pnl_pct:.2%}", strategy="daytrading")
                return DayExitSignal(
                    stock_code=stock_code,
                    reason="partial_tp",
                    current_price=current_price,
                    target_price=buy_price * (1 + self._tp1_pct),
                    sell_ratio=self._tp1_ratio,
                )

        # 5. 2차 전량 익절 (+4.5%)
        if pnl_pct >= self._tp2_pct:
            if self._has_net_profit(buy_price, current_price):
                logger.info("데이트레이딩 2차 익절", stock_code=stock_code, pnl=f"{pnl_pct:.2%}", strategy="daytrading")
                return DayExitSignal(
                    stock_code=stock_code,
                    reason="full_tp",
                    current_price=current_price,
                    target_price=buy_price * (1 + self._tp2_pct),
                )

        # 6. 분할 익절 후 잔량 청산 (VWAP 이탈 또는 3봉 저점 이탈)
        if stock_code in self._partial_done:
            if intraday_vwap > 0 and current_price < intraday_vwap:
                logger.info("분할 후 VWAP 이탈 청산", stock_code=stock_code, strategy="daytrading")
                return DayExitSignal(
                    stock_code=stock_code,
                    reason="post_partial_exit",
                    current_price=current_price,
                    target_price=intraday_vwap,
                )
            recent_low = self._recent_lows.get(stock_code)
            if recent_low and current_price < recent_low:
                logger.info("분할 후 저점 이탈 청산", stock_code=stock_code, strategy="daytrading")
                return DayExitSignal(
                    stock_code=stock_code,
                    reason="post_partial_exit",
                    current_price=current_price,
                    target_price=recent_low,
                )

        return None

    def clear(self, stock_code: str) -> None:
        self._entry_times.pop(stock_code, None)
        self._entry_prices.pop(stock_code, None)
        self._partial_done.discard(stock_code)
        self._recent_lows.pop(stock_code, None)

    def reset_daily(self) -> None:
        self._entry_times.clear()
        self._entry_prices.clear()
        self._partial_done.clear()
        self._recent_lows.clear()

    @staticmethod
    def _has_net_profit(buy_price: float, sell_price: float) -> bool:
        return calculate_net_profit(buy_price, sell_price, 1) > 0
