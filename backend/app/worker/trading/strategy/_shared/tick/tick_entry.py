"""틱 기반 스캘핑 — 진입 실행기.

TickEventEvaluator 가 반환한 SignalEvent 를 받아:
1. CircuitBreaker 체크
2. 중복 보유 체크 (PortfolioManager)
3. 포지션 사이징 (CapitalManager 또는 고정 비율)
4. 시장가 매수 (OrderGateway)
5. TickExitRules 에 진입 등록
"""

from __future__ import annotations

import asyncio
from datetime import datetime

import structlog

from app.common.market.timezone import KST
from app.common.stock.code import normalize_stock_code
from app.worker.trading.core.defaults import BUY_SUCCESS_STATUSES, FILLED_STATUSES
from app.worker.trading.strategy._shared.tick.circuit_breaker import TickCircuitBreaker
from app.worker.trading.strategy._shared.tick.tick_evaluator import SignalEvent
from app.worker.trading.strategy._shared.tick.tick_exit_rules import TickExitRules

logger = structlog.get_logger().bind(component="tick_entry")


async def _resolve_actual_fill_price(
    kis_stock,
    stock_code: str,
    fallback: float,
    max_retries: int = 3,
) -> float:
    """매수 직후 KIS 잔고에서 실 평균단가 조회.

    시장가 주문의 체결가는 주문 시점 가격과 다를 수 있다(슬리피지).
    KIS 잔고 API는 실 체결가를 반영한 평균단가를 돌려주므로 이 값을
    tick_exit_rules 등록과 holding.average_buy_price 초기화에 사용한다.
    실패 시 fallback(주문 기준가)을 반환해 기존 동작을 유지한다.
    """
    target = normalize_stock_code(stock_code)
    for attempt in range(max_retries):
        if attempt > 0:
            await asyncio.sleep(0.2 * attempt)
        try:
            balance = await kis_stock.get_balance()
        except Exception:
            continue
        for item in balance.items:
            if normalize_stock_code(item.stock_code) == target and item.average_price > 0:
                return float(item.average_price)
    return fallback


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
        kis_stock=None,
        max_holdings: int = 6,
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

        # 3. 포지션 사이징 — 매수 직전 KIS 예수금 재조회 × 할당 비율 (progressive)
        # 매수 체결로 예수금이 줄며 다음 투입액도 자연히 감소. 장중 입금도 즉시 반영.
        # 동시 보유 한도(max_holdings) 차단은 risk_manager 가 별도로 담당.
        if capital_manager:
            quantity, allocation = await capital_manager.calculate_quantity_progressive(
                strategy_type,
                event.price,
            )
        else:
            quantity = 1
            allocation = 0

        if quantity <= 0:
            logger.debug(
                "tick entry blocked (insufficient capital)",
                stock_code=stock_code,
                allocation=allocation,
                price=event.price,
            )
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
            "vwap_reversion_entry": "VWAP회귀",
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
            order_error: str | None = None
        except Exception as e:
            trade = None
            order_error = str(e)[:200]
            logger.error("tick entry 매수 실패", stock_code=stock_code, error=order_error)

        if not trade or trade.status not in BUY_SUCCESS_STATUSES:
            logger.warning(
                "tick entry 매수 미체결",
                stock_code=stock_code,
                status=getattr(trade, "status", None),
                error=order_error,
            )
            # scan_detail에 entry_rejected 기록 — UI에서 실패 사유 확인 가능
            try:
                from app.common.logging.scan_detail_logger import record_scan_detail

                pipe_id = await self._redis.get(f"pipeline:scalping:{stock_code}") if self._redis is not None else None
                if pipe_id and self._get_latest_scan_log is not None:
                    scan_log = await self._get_latest_scan_log()
                    if scan_log:
                        fail_reason = (
                            order_error
                            or (trade.error_message if trade and trade.error_message else None)
                            or f"주문 실패 status={getattr(trade, 'status', 'None')}"
                        )
                        await record_scan_detail(
                            db,
                            scan_log_id=scan_log.id,
                            stock_code=stock_code,
                            stock_name=stock_name or "",
                            phase="entry_rejected",
                            block_reason=f"KIS order failed: {fail_reason}",
                            detail=f"qty={quantity} price={event.price} signals={event.signals}",
                            price_at_event=int(event.price),
                            strategy_type=strategy_type,
                            trading_mode="mock",
                            pipeline_id=pipe_id.decode() if isinstance(pipe_id, bytes) else str(pipe_id),
                            # 신호는 발사됐으나 미체결 — 피처 보존(카운터팩추얼 모집단 포함)
                            context=dict(event.details) if event.details else None,
                        )
                        await db.commit()
            except Exception:
                pass  # 로깅 실패 시 조용히 무시
            return False

        # 5. 성공 → exit rules 등록 + circuit breaker 기록
        # 시장가 주문은 주문 시점 가격(event.price)과 실 체결가가 다를 수 있으므로
        # KIS 잔고 API에서 실 평균단가를 조회해 exit 판정에 정확한 기준 적용.
        order_price = trade.price if trade.price > 0 else event.price
        actual_price = order_price
        if kis_stock is not None and trade.status in FILLED_STATUSES:
            actual_price = await _resolve_actual_fill_price(
                kis_stock,
                stock_code,
                fallback=order_price,
            )
            if abs(actual_price - order_price) / max(order_price, 1) > 0.001:
                logger.info(
                    "tick entry 체결가 보정",
                    stock_code=stock_code,
                    order_price=order_price,
                    actual_price=actual_price,
                    slippage_pct=round((actual_price - order_price) / order_price * 100, 3),
                )
        # entry_time 은 함수 시작 시점의 stale `now` 가 아니라 *현재* 시각으로 등록.
        # try_enter 내부의 KIS 호출(rate limit retry 포함)이 90s+ 걸리면 stale `now` 를
        # 그대로 쓸 경우 elapsed 가 처음부터 90초 이상으로 계산되어 BE+/timeout 즉발하는
        # false-trigger 발생 (5/8 11:14 모베이스전자, 11:44 현대무벡스, 11:51 휴림로봇 사례).
        entry_time = datetime.now(KST)
        self._exit_rules.register_entry(
            stock_code,
            event.primary_signal(),
            float(actual_price),
            entry_time,
        )
        self._cb.record_entry(stock_code, entry_time)

        if capital_manager:
            await capital_manager.reserve(strategy_type, trade.price * trade.quantity)

        # 5.5. KIS 체결 확인(filled/simulated) 시만 holding 즉시 반영
        # unconfirmed는 60초 후 KIS sync가 담당 (Source of Truth 단순화)
        if trade.status in FILLED_STATUSES:
            try:
                await portfolio.update_after_buy(
                    stock_code=stock_code,
                    stock_name=stock_name,
                    quantity=trade.quantity,
                    price=int(actual_price),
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
                        # 진입 시점 호가/구간 틱 피처 영속화 — 임계값 튜닝 카운터팩추얼용
                        context=dict(event.details) if event.details else None,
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
