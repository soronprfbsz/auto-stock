"""리스크 관리 (손실률, 거래 횟수, 중복 주문 방지)"""

from datetime import datetime, timezone

import structlog

logger = structlog.get_logger()

# 거래 비용 상수
COMMISSION_RATE = 0.00015  # 수수료 0.015% (매수·매도 양방향)
TAX_RATE = 0.0018  # 증권거래세 0.18% (매도 시만, 코스닥 0.15% + 농특세 0.03%, 2026년)


def calculate_net_profit(buy_price: float, sell_price: float, quantity: int) -> float:
    """거래 비용(수수료 + 세금)을 반영한 순수익을 계산한다."""
    buy_cost = buy_price * quantity * COMMISSION_RATE
    sell_cost = sell_price * quantity * (COMMISSION_RATE + TAX_RATE)
    gross_profit = (sell_price - buy_price) * quantity
    return gross_profit - buy_cost - sell_cost


class RiskManager:
    """매매 리스크 관리"""

    def __init__(self, config: dict | None = None) -> None:
        cfg = config or {}
        # 리스크 한도 — None이면 해당 체크를 건너뜀 (전략에 맞지 않는 제한은 설정하지 않음)
        self.daily_max_loss_rate: float | None = cfg.get("daily_max_loss_rate")
        self.max_consecutive_losses: int | None = cfg.get("max_consecutive_losses")
        self.daily_max_trades: int | None = cfg.get("daily_max_trades")
        self.daily_max_order_amount: int | None = cfg.get("daily_max_order_amount")
        self.min_order_interval_sec: int | None = cfg.get("min_order_interval_sec")
        self._max_concurrent_holdings: int = cfg.get("max_concurrent_holdings", 10)

        # 상태 추적
        self._daily_trade_count: int = 0
        self._daily_order_amount: int = 0
        self._consecutive_losses: int = 0
        self._daily_profit_loss: int = 0
        self._last_order_times: dict[str, datetime] = {}
        self._is_daily_stopped: bool = False
        self._last_reset_date: str = ""

    def check_can_trade(
        self,
        stock_code: str,
        order_amount: int,
        total_asset: int,
        current_holding_count: int = 0,
    ) -> tuple[bool, str]:
        """거래 가능 여부 확인. (가능여부, 사유) 반환"""
        self._maybe_reset_daily()

        # 동시 보유 종목 수 제한
        if current_holding_count >= self._max_concurrent_holdings:
            return False, f"동시 보유 {current_holding_count}개>=max={self._max_concurrent_holdings}개"

        # 일일 거래 중단 상태 (daily_max_loss_rate 설정 시에만)
        if self._is_daily_stopped:
            limit_pct = self.daily_max_loss_rate * 100 if self.daily_max_loss_rate else 0
            return False, f"일일 손실 한도({limit_pct:.1f}%) 초과로 거래 중단"

        # 일일 거래 횟수 (설정 시에만)
        if self.daily_max_trades is not None and self._daily_trade_count >= self.daily_max_trades:
            return False, f"일일 거래 횟수 {self._daily_trade_count}>=max={self.daily_max_trades}"

        # 일일 주문 금액 상한 (설정 시에만)
        if (
            self.daily_max_order_amount is not None
            and self._daily_order_amount + order_amount > self.daily_max_order_amount
        ):
            return False, (
                f"일일 주문액 누적={self._daily_order_amount:,}+주문={order_amount:,}"
                f">max={self.daily_max_order_amount:,}원"
            )

        # 연속 손실 횟수 (설정 시에만)
        if self.max_consecutive_losses is not None and self._consecutive_losses >= self.max_consecutive_losses:
            return False, f"연속 손실 {self._consecutive_losses}회>=max={self.max_consecutive_losses}회"

        # 동일 종목 최소 주문 간격 (설정 시에만)
        if self.min_order_interval_sec is not None:
            last_time = self._last_order_times.get(stock_code)
            if last_time:
                elapsed = (datetime.now(timezone.utc) - last_time).total_seconds()
                if elapsed < self.min_order_interval_sec:
                    remaining = int(self.min_order_interval_sec - elapsed)
                    return False, (
                        f"동일 종목 주문 간격 elapsed={int(elapsed)}s<min={self.min_order_interval_sec}s"
                        f" (잔여 {remaining}s)"
                    )

        return True, "OK"

    def record_trade(self, stock_code: str, order_amount: int, profit_loss: int = 0, total_asset: int = 0) -> None:
        """거래 기록 (리스크 상태 업데이트)"""
        self._daily_trade_count += 1
        self._daily_order_amount += order_amount
        self._daily_profit_loss += profit_loss
        self._last_order_times[stock_code] = datetime.now(timezone.utc)

        # 손실 추적
        if profit_loss < 0:
            self._consecutive_losses += 1
        else:
            self._consecutive_losses = 0

        # 일일 손실률 체크 및 한도 초과 시 거래 중단 (설정 시에만)
        if self.daily_max_loss_rate is not None and self._daily_profit_loss < 0 and total_asset > 0:
            daily_loss_rate = self._daily_profit_loss / total_asset
            if daily_loss_rate <= self.daily_max_loss_rate:
                self._is_daily_stopped = True
                logger.warning(
                    "일일 손실 한도 도달, 거래 중단",
                    daily_loss=self._daily_profit_loss,
                    rate=daily_loss_rate,
                )
            else:
                logger.warning("일일 손실 누적", daily_loss=self._daily_profit_loss, rate=daily_loss_rate)
        elif self._daily_profit_loss < 0:
            logger.warning("일일 손실 누적", daily_loss=self._daily_profit_loss)

    def check_stop_loss(self, profit_rate: float) -> bool:
        """손절 여부 판단"""
        return profit_rate <= self.stop_loss_rate

    def check_take_profit(self, profit_rate: float) -> bool:
        """익절 여부 판단"""
        return profit_rate >= self.take_profit_rate

    def _maybe_reset_daily(self) -> None:
        """날짜 변경 시 일일 카운터 초기화 (KST 기준)"""
        from app.common.market.timezone import now_kst as _now_kst

        now_kst = _now_kst()
        today = now_kst.strftime("%Y-%m-%d")
        if today != self._last_reset_date:
            self._daily_trade_count = 0
            self._daily_order_amount = 0
            self._daily_profit_loss = 0
            self._consecutive_losses = 0
            self._is_daily_stopped = False
            self._last_order_times.clear()
            self._last_reset_date = today
