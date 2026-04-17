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
from app.worker.trading.core.defaults import BUY_SUCCESS_STATUSES, FILLED_STATUSES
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
        position_ratio: float = 0.33,
        redis=None,
        get_latest_scan_log=None,
    ) -> None:
        self._exit_rules = exit_rules
        self._cb = circuit_breaker
        self._position_ratio = position_ratio
        self._redis = redis
        self._get_latest_scan_log = get_latest_scan_log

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

        # 3. 포지션 사이징 — 고정 비율 (레인지 매매: 빈도로 수익, 배팅은 일정)
        if capital_manager:
            quantity = capital_manager.calculate_quantity(
                strategy_type,
                event.price,
                self._position_ratio,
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

        if not trade or trade.status not in BUY_SUCCESS_STATUSES:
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

        # 5.5. KIS 체결 확인(filled/simulated) 시만 holding 즉시 반영
        # unconfirmed는 60초 후 KIS sync가 담당 (Source of Truth 단순화)
        if trade.status in FILLED_STATUSES:
            try:
                await portfolio.update_after_buy(
                    stock_code=stock_code,
                    stock_name=stock_name,
                    quantity=trade.quantity,
                    price=int(actual_price),
                    strategy_type=strategy_type,
                )
            except Exception as e:
                logger.warning("holding 즉시 반영 실패 (KIS sync로 복구됨)", stock_code=stock_code, error=str(e))

        # 6. scan_detail에 entry phase 기록 (파이프라인 완결)
        if self._redis is not None and self._get_latest_scan_log is not None:
            try:
                from app.common.logging.scan_detail_logger import record_scan_detail

                scan_log = await self._get_latest_scan_log()
                pipe_id = await self._redis.get(f"pipeline:scalping:{stock_code}")
                if scan_log and pipe_id:
                    await record_scan_detail(
                        db,
                        scan_log_id=scan_log.id,
                        stock_code=stock_code,
                        stock_name=stock_name,
                        phase="entry",
                        signals=event.signals,
                        score=event.score * 100,
                        detail=f"{trade_reason} qty={trade.quantity}",
                        price_at_event=int(actual_price),
                        strategy_type=strategy_type,
                        trading_mode=trade.trading_mode,
                        pipeline_id=pipe_id,
                    )
                    await db.commit()
            except Exception as e:
                logger.debug("entry phase 기록 실패", stock_code=stock_code, error=str(e))

        logger.info(
            "tick entry 매수 체결",
            stock_code=stock_code,
            signals=event.signals,
            price=actual_price,
            quantity=trade.quantity,
            trade_reason=trade_reason,
        )
        return True
