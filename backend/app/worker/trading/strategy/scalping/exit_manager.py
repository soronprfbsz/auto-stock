"""청산 관리 (ATR 기반 동적 손절/분할익절/트레일링 스탑/시간 초과) - AI 호출 없이 규칙 기반

Phase 5 리팩토링: 손절가 계산, net profit 판정, 경과 시간 판정,
상태 딕셔너리 관리 등 공통 로직은 ``app.worker.trading.exit.manager`` 로
이동했다. 이 파일에는 스캘핑 고유 로직(max_hold_minutes,
high_watermark 기반 trailing stop, DB 상태 복구)만 남아 있다.
"""

from dataclasses import dataclass
from datetime import datetime

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.worker.trading.exit import (
    ExitStateMixin,
    compute_atr_stop_price_clamped,
    compute_atr_take_profit_price,
    compute_breakeven_price,
    compute_take_profit_price,
    has_net_profit,
    is_minutes_elapsed,
    load_exit_rules,
    seconds_since,
)

logger = structlog.get_logger()


@dataclass
class ExitSignal:
    """청산 신호"""

    stock_code: str
    reason: str  # stop_loss | partial_take_profit | take_profit | trailing_stop | time_exit
    current_price: float
    target_price: float
    sell_ratio: float = 1.0  # 매도 비율 (0.5 = 50%)


class ExitManager(ExitStateMixin):
    """규칙 기반 청산 관리 (스캘핑 전용)"""

    def __init__(self, config: dict | None = None) -> None:
        super().__init__()
        ec = load_exit_rules(config, strategy_type="scalping")

        self._sl_atr_mult: float = ec.stop_loss.atr_multiplier
        self._tp_atr_mult: float = ec.take_profit.atr_multiplier
        self._min_sl_pct: float = ec.stop_loss.min_pct if ec.stop_loss.min_pct != 0 else -0.01
        self._max_sl_pct: float = ec.stop_loss.max_pct if ec.stop_loss.max_pct != 0 else -0.03
        self._trailing_enabled: bool = ec.trailing_stop.is_enabled
        self._trailing_atr_mult: float = ec.trailing_stop.atr_multiplier

        # 퍼센트 기반 익절 (스캘핑용)
        self._tp_pct: float = ec.take_profit.pct
        # 분할 익절: 첫 번째 목표에서 50% 청산 (0이면 비활성)
        levels = ec.partial_take_profit.levels
        self._partial_tp_pct: float = levels[0].pct if levels else 0.0
        self._partial_tp_ratio: float = levels[0].sell_ratio if levels else 0.5
        # 시간 초과 강제 청산 (분 단위, 0이면 비활성)
        self._max_hold_minutes: int = (
            ec.max_hold.value if ec.max_hold.is_enabled and ec.max_hold.mode == "minutes" else 0
        )
        # 손익분기 매도 (breakeven_exit)
        self._breakeven_enabled: bool = ec.breakeven_exit.is_enabled
        self._breakeven_trigger_minutes: int = ec.breakeven_exit.trigger_minutes

        # 스캘핑 고유 상태
        self._high_watermarks: dict[str, float] = {}

    def record_entry(self, stock_code: str) -> None:
        """매수 시점 기록"""
        self._record_entry_time(stock_code)

    def check_exit(
        self,
        stock_code: str,
        current_price: float,
        buy_price: float,
        atr: float,
        quantity: int = 1,
    ) -> ExitSignal | None:
        if buy_price <= 0:
            return None

        entry_time = self._get_entry_time(stock_code)

        # 1. 손익분기 매도: trigger_minutes 경과 + 현재가 ≥ 손익분기가
        if self._breakeven_enabled and entry_time is not None:
            elapsed_sec = seconds_since(entry_time) or 0.0
            if elapsed_sec >= self._breakeven_trigger_minutes * 60:
                breakeven_price = compute_breakeven_price(buy_price)
                if current_price >= breakeven_price:
                    logger.info(
                        "손익분기 매도",
                        stock_code=stock_code,
                        minutes=round(elapsed_sec / 60, 1),
                        breakeven=round(breakeven_price),
                        price=current_price,
                        strategy="scalping",
                    )
                    return ExitSignal(
                        stock_code=stock_code,
                        reason="breakeven_exit",
                        current_price=current_price,
                        target_price=breakeven_price,
                    )

        # 2. 시간 초과 강제 청산 (ATR 무관)
        if is_minutes_elapsed(entry_time, self._max_hold_minutes):
            elapsed = seconds_since(entry_time) or 0.0
            logger.info(
                "시간 초과 강제 청산",
                stock_code=stock_code,
                minutes=round(elapsed / 60, 1),
                strategy="scalping",
            )
            return ExitSignal(
                stock_code=stock_code,
                reason="time_exit",
                current_price=current_price,
                target_price=current_price,
            )

        # 3. Stop loss
        # ATR 기반 손절은 너무 촘촘해지지 않도록 최소/최대 손절 폭 사이로 clamp 한다.
        stop_loss_price = compute_atr_stop_price_clamped(
            buy_price=buy_price,
            atr=atr,
            atr_multiplier=self._sl_atr_mult,
            min_pct=self._min_sl_pct,
            max_pct=self._max_sl_pct,
        )
        if current_price <= stop_loss_price:
            logger.info(
                "손절",
                stock_code=stock_code,
                price=current_price,
                stop=round(stop_loss_price),
                strategy="scalping",
            )
            return ExitSignal(
                stock_code=stock_code,
                reason="stop_loss",
                current_price=current_price,
                target_price=stop_loss_price,
            )

        # 4. 분할 익절 (첫 번째 목표 도달 시 50% 청산)
        if self._partial_tp_pct > 0 and not self._is_partial_done(stock_code):
            partial_target = compute_take_profit_price(buy_price, self._partial_tp_pct)
            if current_price >= partial_target and has_net_profit(buy_price, current_price, quantity):
                self._mark_partial_done(stock_code)
                logger.info(
                    "분할 익절",
                    stock_code=stock_code,
                    price=current_price,
                    target=round(partial_target),
                    ratio=self._partial_tp_ratio,
                    strategy="scalping",
                )
                return ExitSignal(
                    stock_code=stock_code,
                    reason="partial_take_profit",
                    current_price=current_price,
                    target_price=partial_target,
                    sell_ratio=self._partial_tp_ratio,
                )

        # 5. 전량 익절
        if self._tp_pct > 0:
            pct_target = compute_take_profit_price(buy_price, self._tp_pct)
            if current_price >= pct_target and has_net_profit(buy_price, current_price, quantity):
                logger.info(
                    "익절",
                    stock_code=stock_code,
                    price=current_price,
                    target=round(pct_target),
                    strategy="scalping",
                )
                return ExitSignal(
                    stock_code=stock_code,
                    reason="take_profit",
                    current_price=current_price,
                    target_price=pct_target,
                )
        elif atr > 0:
            take_profit_price = compute_atr_take_profit_price(buy_price, atr, self._tp_atr_mult)
            if current_price >= take_profit_price:
                logger.info(
                    "ATR 익절",
                    stock_code=stock_code,
                    price=current_price,
                    target=round(take_profit_price),
                    strategy="scalping",
                )
                return ExitSignal(
                    stock_code=stock_code,
                    reason="take_profit",
                    current_price=current_price,
                    target_price=take_profit_price,
                )

        # 6. Trailing stop (ATR 필요, 분할 익절 후 나머지에 적용)
        if (
            self._trailing_enabled
            and atr > 0
            and stock_code in self._high_watermarks
            and self._is_partial_done(stock_code)
        ):
            high = self._high_watermarks[stock_code]
            trailing_stop_price = high - (atr * self._trailing_atr_mult)
            if current_price <= trailing_stop_price and has_net_profit(buy_price, current_price, quantity):
                logger.info(
                    "트레일링 스탑",
                    stock_code=stock_code,
                    price=current_price,
                    high=round(high),
                    strategy="scalping",
                )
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
        self._clear_state(stock_code)

    async def restore_state(self, db: AsyncSession, strategy_type: str, trading_mode: str = "mock") -> None:
        """재시작 시 보유 종목의 진입 시점/분할 익절 상태를 DB에서 복구"""
        from sqlalchemy import func

        from app.domains.portfolio.models import Holding
        from app.domains.trade.models import Trade

        holdings = (
            (
                await db.execute(
                    select(Holding).where(
                        Holding.strategy_type == strategy_type,
                        Holding.trading_mode == trading_mode,
                    )
                )
            )
            .scalars()
            .all()
        )

        for h in holdings:
            # 가장 최근 매수 체결 시각 복구
            buy_time_col = func.coalesce(Trade.executed_at, Trade.created_at)
            latest_buy = (
                await db.execute(
                    select(Trade)
                    .where(
                        Trade.stock_code == h.stock_code,
                        Trade.strategy_type == strategy_type,
                        Trade.side == "buy",
                        Trade.status.in_(["filled", "simulated"]),
                        Trade.trading_mode == trading_mode,
                    )
                    .order_by(buy_time_col.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()

            if latest_buy:
                entry_time: datetime = latest_buy.executed_at or latest_buy.created_at
                self._entry_times[h.stock_code] = entry_time
                # high watermark: 매수가로 초기화 (틱 수신하면 갱신됨)
                self._high_watermarks[h.stock_code] = float(h.average_buy_price)

                # 분할 익절 완료 여부: 매수 이후 매도가 있으면 완료로 간주
                sell_count = (
                    await db.execute(
                        select(func.count())
                        .select_from(Trade)
                        .where(
                            Trade.stock_code == h.stock_code,
                            Trade.strategy_type == strategy_type,
                            Trade.side == "sell",
                            Trade.status.in_(["filled", "simulated"]),
                            Trade.trading_mode == trading_mode,
                            buy_time_col > entry_time,
                        )
                    )
                ).scalar() or 0
                if sell_count > 0:
                    self._mark_partial_done(h.stock_code)

                logger.info(
                    "청산 상태 복구",
                    stock_code=h.stock_code,
                    entry_time=entry_time.isoformat(),
                    partial_done=self._is_partial_done(h.stock_code),
                    strategy="scalping",
                )
