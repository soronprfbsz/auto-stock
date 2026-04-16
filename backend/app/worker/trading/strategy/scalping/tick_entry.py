"""틱 기반 스캘핑 — 진입 실행기.

TickEventEvaluator 가 반환한 SignalEvent 를 받아:
1. CircuitBreaker 체크
2. 중복 보유 체크 (PortfolioManager)
3. 포지션 사이징 (CapitalManager 또는 고정 비율)
4. 시장가 매수 (OrderGateway)
5. TickExitRules 에 진입 등록
"""

from __future__ import annotations

from datetime import datetime

import structlog

from app.common.market.timezone import KST
from app.worker.trading.strategy.scalping.circuit_breaker import TickCircuitBreaker
from app.worker.trading.strategy.scalping.tick_evaluator import SignalEvent
from app.worker.trading.strategy.scalping.tick_exit_rules import TickExitRules

logger = structlog.get_logger().bind(component="tick_entry")


class TickEntryExecutor:
    def __init__(
        self,
        exit_rules: TickExitRules,
        circuit_breaker: TickCircuitBreaker,
        *,
        min_ratio: float = 0.25,
        base_ratio: float = 0.35,
        max_ratio: float = 0.50,
    ) -> None:
        self._exit_rules = exit_rules
        self._cb = circuit_breaker
        self._min_ratio = min_ratio
        self._base_ratio = base_ratio
        self._max_ratio = max_ratio

    async def try_enter(
        self,
        event: SignalEvent,
        *,
        portfolio,
        order_gateway,
        capital_manager,
        strategy_type: str,
        db,
    ) -> bool:
        """신호 이벤트를 받아 매수를 시도한다. 성공 시 True."""
        stock_code = event.stock_code
        now = datetime.now(KST)

        # 1. 회로차단기
        if not self._cb.can_enter(stock_code, now):
            logger.debug(
                "tick entry blocked (circuit breaker)",
                stock_code=stock_code,
                reason=self._cb.block_reason,
            )
            return False

        # 2. 이미 보유 중이면 skip (cross-strategy 포함)
        existing = await portfolio.get_holding(stock_code)
        if existing:
            logger.debug("tick entry blocked (already holding)", stock_code=stock_code)
            return False

        # 3. 포지션 사이징 — 신호 수 기반 3-tier (UI 설정의 min/base/max 비율)
        signal_count = len(event.signals)
        if signal_count >= 4:
            position_ratio = self._max_ratio
        elif signal_count >= 3:
            position_ratio = self._base_ratio
        else:
            position_ratio = self._min_ratio

        if capital_manager:
            quantity = capital_manager.calculate_quantity(
                strategy_type,
                event.price,
                position_ratio,
            )
        else:
            quantity = 1

        if quantity <= 0:
            logger.debug("tick entry blocked (insufficient capital)", stock_code=stock_code)
            return False

        # 4. 시장가 매수
        if not order_gateway:
            logger.debug("tick entry blocked (no order_gateway)")
            return False

        _abbr = {
            "orderbook_imbalance": "호가",
            "tick_impulse": "체결",
            "volume_spike": "거래량",
            "momentum_breakout": "돌파",
            "range_bottom_entry": "구간하단",
            "strength_surge": "수급급변",
        }
        trade_reason = "+".join(_abbr.get(s, s) for s in event.signals)
        try:
            from app.common.stock.resolver import resolve_stock_name

            stock_name = await resolve_stock_name(db, stock_code, None)
            trade = await order_gateway.execute_buy(
                strategy_type=strategy_type,
                stock_code=stock_code,
                quantity=quantity,
                price=0,  # 시장가
                estimated_price=event.price,
                stock_name=stock_name,
                trade_reason=trade_reason,
            )
        except Exception as e:
            logger.error("tick entry 매수 실패", stock_code=stock_code, error=str(e))
            return False

        if not trade or trade.status not in ("filled", "simulated"):
            logger.warning(
                "tick entry 매수 미체결",
                stock_code=stock_code,
                status=getattr(trade, "status", None),
            )
            return False

        # 5. 성공 → exit rules 등록 + circuit breaker 기록
        actual_price = trade.price if trade.price > 0 else event.price
        self._exit_rules.register_entry(
            stock_code,
            event.primary_signal(),
            float(actual_price),
            now,
        )
        self._cb.record_entry(stock_code, now)

        if capital_manager:
            capital_manager.reserve(strategy_type, trade.price * trade.quantity)

        logger.info(
            "tick entry 매수 체결",
            stock_code=stock_code,
            signals=event.signals,
            price=actual_price,
            quantity=trade.quantity,
            trade_reason=trade_reason,
        )
        return True
