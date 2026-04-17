"""분할 익절 + 트레일링 상태 머신 (NONE → STAGE_1 → STAGE_2 → CLOSED).

architect 설계서 §6 기반. 공용 ExitStateMixin 을 상속해 진입 시각/상태 공통 관리.
sell_ratio 는 원래 수량(original_qty) 기준이며, 마지막 stage 는 잔여 전량으로 보정한다.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from typing import TYPE_CHECKING

import structlog

from app.worker.trading.exit import ExitStateMixin
from app.worker.trading.exit.schema import PartialLevel

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger()


class PartialStage(IntEnum):
    NONE = 0
    STAGE_1_DONE = 1
    STAGE_2_DONE = 2
    CLOSED = 3


@dataclass
class ExitSignal:
    """분할/트레일링/시그널 exit 판정 결과."""

    stock_code: str
    reason: str
    sell_ratio: float
    current_price: float
    target_price: float


@dataclass
class _PositionState:
    buy_price: float
    original_qty: int
    stage: PartialStage
    high_watermark: float  # STAGE_2 진입 후 트레일링 기준 고점


class PartialExitManager(ExitStateMixin):
    """50/30 분할 익절 + 고점 트레일링 상태 머신.

    사용 순서:
        record_entry → (update_price / next_exit_signal) 반복 →
        mark_stage1_done / mark_stage2_done / mark_closed → clear
    """

    def __init__(self, levels: list[PartialLevel], trailing_pct: float) -> None:
        super().__init__()
        if len(levels) < 2:
            raise ValueError("scalping_momentum 은 최소 2개 partial level 필요 (50/30)")
        self._level1 = levels[0]
        self._level2 = levels[1]
        # trailing_pct 는 음수 (예: -0.005)
        self._trailing_pct = trailing_pct
        self._positions: dict[str, _PositionState] = {}

    # ── 진입/정리 ──

    def record_entry(self, stock_code: str, buy_price: float, quantity: int) -> None:
        self._record_entry_time(stock_code)
        self._positions[stock_code] = _PositionState(
            buy_price=buy_price,
            original_qty=quantity,
            stage=PartialStage.NONE,
            high_watermark=buy_price,
        )

    def clear(self, stock_code: str) -> None:
        self._positions.pop(stock_code, None)
        self._clear_state(stock_code)

    # ── 조회/전이 ──

    def get_stage(self, stock_code: str) -> PartialStage:
        pos = self._positions.get(stock_code)
        return pos.stage if pos else PartialStage.NONE

    def update_price(self, stock_code: str, price: float) -> None:
        """고점 갱신. STAGE_2 이후에만 트레일링 기준이 된다."""
        pos = self._positions.get(stock_code)
        if not pos:
            return
        if price > pos.high_watermark:
            pos.high_watermark = price

    def mark_stage1_done(self, stock_code: str) -> None:
        pos = self._positions.get(stock_code)
        if pos and pos.stage == PartialStage.NONE:
            pos.stage = PartialStage.STAGE_1_DONE

    def mark_stage2_done(self, stock_code: str) -> None:
        pos = self._positions.get(stock_code)
        if pos and pos.stage == PartialStage.STAGE_1_DONE:
            pos.stage = PartialStage.STAGE_2_DONE
            # 트레일링 기준 고점 리셋 — STAGE_2 도달 시점의 현재 고점부터 트레일
            pos.high_watermark = max(pos.high_watermark, pos.buy_price)

    def mark_closed(self, stock_code: str) -> None:
        pos = self._positions.get(stock_code)
        if pos:
            pos.stage = PartialStage.CLOSED

    # ── 판정 ──

    def next_exit_signal(self, stock_code: str, current_price: float) -> ExitSignal | None:
        """분할/트레일링 판정만 수행. stop_loss/time/signal 은 상위에서 처리.

        우선순위 (위가 우선):
            NONE → STAGE_1 (pnl >= level1.pct)
            STAGE_1 → STAGE_2 (pnl >= level2.pct)
            STAGE_2 → CLOSED (price <= high * (1 + trailing_pct))
        """
        pos = self._positions.get(stock_code)
        if not pos or pos.stage == PartialStage.CLOSED:
            return None
        if pos.buy_price <= 0:
            return None

        pnl_pct = (current_price - pos.buy_price) / pos.buy_price

        if pos.stage == PartialStage.NONE:
            if pnl_pct >= self._level1.pct:
                return ExitSignal(
                    stock_code=stock_code,
                    reason="partial_tp_1",
                    sell_ratio=self._level1.sell_ratio,
                    current_price=current_price,
                    target_price=pos.buy_price * (1 + self._level1.pct),
                )
            return None

        if pos.stage == PartialStage.STAGE_1_DONE:
            if pnl_pct >= self._level2.pct:
                return ExitSignal(
                    stock_code=stock_code,
                    reason="partial_tp_2",
                    sell_ratio=self._level2.sell_ratio,
                    current_price=current_price,
                    target_price=pos.buy_price * (1 + self._level2.pct),
                )
            return None

        if pos.stage == PartialStage.STAGE_2_DONE:
            trailing_trigger = pos.high_watermark * (1 + self._trailing_pct)
            if current_price <= trailing_trigger:
                # 잔여 전량 청산 — sell_ratio=1.0 (상위에서 잔여 수량 기준으로 해석)
                return ExitSignal(
                    stock_code=stock_code,
                    reason="trailing_stop",
                    sell_ratio=1.0,
                    current_price=current_price,
                    target_price=trailing_trigger,
                )
            return None

        return None

    # ── DB 상태 복구 ──

    async def restore_state(self, db: "AsyncSession", strategy_type: str, trading_mode: str = "mock") -> None:
        """재시작 시 보유 종목의 매수 시점과 분할 익절 stage 를 복구한다.

        stage 추정:
          - 매수 이후 체결된 sell_count = 0 → NONE
          - sell_count = 1 → STAGE_1_DONE
          - sell_count = 2 → STAGE_2_DONE
          - sell_count >= 3 → CLOSED
        """
        from sqlalchemy import func, select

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

        buy_time_col = func.coalesce(Trade.executed_at, Trade.created_at)
        for h in holdings:
            latest_buy = (
                await db.execute(
                    select(Trade)
                    .where(
                        Trade.stock_code == h.stock_code,
                        Trade.strategy_type == strategy_type,
                        Trade.side == "buy",
                        Trade.status.in_(["filled", "simulated", "unconfirmed"]),
                        Trade.trading_mode == trading_mode,
                    )
                    .order_by(buy_time_col.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if not latest_buy:
                continue

            entry_time = latest_buy.executed_at or latest_buy.created_at
            self._entry_times[h.stock_code] = entry_time

            sell_count = (
                await db.execute(
                    select(func.count())
                    .select_from(Trade)
                    .where(
                        Trade.stock_code == h.stock_code,
                        Trade.strategy_type == strategy_type,
                        Trade.side == "sell",
                        Trade.status.in_(["filled", "simulated", "unconfirmed"]),
                        Trade.trading_mode == trading_mode,
                        buy_time_col > entry_time,
                    )
                )
            ).scalar() or 0

            stage = PartialStage.NONE
            if sell_count == 1:
                stage = PartialStage.STAGE_1_DONE
            elif sell_count == 2:
                stage = PartialStage.STAGE_2_DONE
            elif sell_count >= 3:
                stage = PartialStage.CLOSED

            self._positions[h.stock_code] = _PositionState(
                buy_price=float(h.average_buy_price),
                original_qty=int(h.quantity) if sell_count == 0 else int(h.quantity) * 2,
                stage=stage,
                high_watermark=float(h.average_buy_price),
            )
            logger.info(
                "scalping_momentum 상태 복구",
                stock_code=h.stock_code,
                stage=stage.name,
                sell_count=sell_count,
            )
