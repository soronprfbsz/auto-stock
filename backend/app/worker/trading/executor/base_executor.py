"""주문 실행 공통 베이스"""

import asyncio
from datetime import datetime, timezone

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.market.hours import REAL_SCHEDULE
from app.common.market.ticksize import krx_tick_size
from app.common.market.timezone import KST, now_kst
from app.common.stock.code import normalize_stock_code
from app.common.stock.resolver import ensure_stock_registered, resolve_stock_name
from app.domains.trade.models import Trade
from app.worker.trading.core.defaults import IS_DEV

logger = structlog.get_logger()

# 매수 주문 실패 시 재시도 백오프 (초). rate limit은 rest_client에서 이미 4회 처리하므로
# 그 외 일시 실패(KIS 거부, 네트워크 등)에만 짧게 1~2회 재시도하면 충분.
_BUY_RETRY_BACKOFFS = [0.5, 1.5]
DEFAULT_BUY_MAX_RETRIES = len(_BUY_RETRY_BACKOFFS)


class BaseOrderExecutor:
    """OrderManager/SharedOrderGateway 공통 주문 실행 로직"""

    def __init__(self, kis_stock, db: AsyncSession) -> None:
        self._kis = kis_stock
        self._db = db

    @staticmethod
    def _krx_tick_size(price: int) -> int:
        """KRX 호가단위 (app.common.market.ticksize.krx_tick_size 위임)."""
        return krx_tick_size(price)

    def _normalize_limit_price(self, side: str, price: int | float) -> int:
        """지정가 주문가격을 호가단위에 맞게 보정한다.

        - buy: 체결 가능성 확보를 위해 올림 보정
        - sell: 체결 가능성 확보를 위해 내림 보정
        - KIS API는 정수만 허용하므로 최종 반환값은 반드시 int.
        """
        price_int = int(price) if price else 0
        if price_int <= 0:
            return 0
        tick = self._krx_tick_size(price_int)
        remainder = price_int % tick
        if remainder == 0:
            return price_int
        if side == "buy":
            return price_int + (tick - remainder)
        return price_int - remainder

    async def _resolve_execution_fill(
        self,
        order_no: str,
        fallback_price: int,
        fallback_quantity: int,
    ) -> tuple[int, int, datetime, bool]:
        """KIS 당일 체결내역에서 실제 체결가/수량을 조회한다.

        Returns:
            (fill_price, fill_quantity, executed_at, confirmed)
            confirmed=True이면 KIS 체결내역에서 실제 확인된 것.
            confirmed=False이면 5회 재시도 후에도 미확인 → fallback 값 사용.
        """
        if not order_no:
            return fallback_price, fallback_quantity, datetime.now(timezone.utc), False

        # 장 마감 동시호가(15:20~15:30)는 15:30:00에 단일가로 일괄 체결되므로
        # 그 전엔 KIS 체결내역에 잡히지 않는다. 폴링이 의미 없으니 즉시 unconfirmed
        # 로 리턴하고, 15:30 이후 trade_reconciler 가 체결내역 매칭으로 filled 승격.
        now = now_kst()
        if REAL_SCHEDULE.is_closing_auction(now.hour, now.minute):
            logger.info(
                "동시호가 구간 — 체결 확인 폴링 생략 (reconciler 후속 보정)",
                order_no=order_no,
                quantity=fallback_quantity,
            )
            return fallback_price, fallback_quantity, datetime.now(timezone.utc), False

        for attempt in range(5):
            if attempt > 0:
                await asyncio.sleep(0.5 * attempt)  # 0.5s → 1.0s → 1.5s → 2.0s
            try:
                executions = await self._kis.get_executions()
            except Exception:
                executions = []

            matched = [e for e in executions if e.order_no == order_no and e.quantity > 0]
            if matched:
                total_qty = sum(e.quantity for e in matched)
                total_amount = sum(e.total_amount for e in matched)
                fill_price = int(total_amount / total_qty) if total_qty > 0 and total_amount > 0 else matched[0].price
                executed_at = datetime.now(timezone.utc)
                order_date = matched[0].order_date
                order_time = matched[0].order_time
                if len(order_date) == 8 and len(order_time) >= 6:
                    try:
                        kst_dt = datetime.strptime(f"{order_date}{order_time[:6]}", "%Y%m%d%H%M%S").replace(
                            tzinfo=KST,
                        )
                        executed_at = kst_dt.astimezone(timezone.utc)
                    except ValueError:
                        executed_at = datetime.now(timezone.utc)
                return fill_price or fallback_price, total_qty or fallback_quantity, executed_at, True

        # 5회 재시도 후에도 체결 내역 미확인 → fallback + unconfirmed
        logger.warning(
            "주문 체결 미확인 — unconfirmed 상태로 기록",
            order_no=order_no,
            fallback_quantity=fallback_quantity,
        )
        return fallback_price, fallback_quantity, datetime.now(timezone.utc), False

    async def resolve_name(self, stock_code: str, stock_name: str | None = None) -> str:
        if stock_name and stock_name != stock_code:
            return stock_name
        return await resolve_stock_name(self._db, stock_code, self._kis)

    async def register_stock(self, stock_code: str, stock_name: str) -> None:
        await ensure_stock_registered(self._db, stock_code, stock_name, self._kis)

    async def _buy_with_retry(self, stock_code: str, quantity: int, order_price: int, max_retries: int):
        """매수 KIS 호출에만 적용되는 retry helper.

        - 첫 시도가 is_success=True면 즉시 반환 (이중 체결 방지)
        - is_success=False 또는 exception일 때만 재시도
        - rate limit은 rest_client에서 이미 4회 처리되므로 그 외 일시 실패용
        """
        last_result = None
        last_exc: Exception | None = None
        for attempt in range(max_retries + 1):
            if attempt > 0:
                await asyncio.sleep(_BUY_RETRY_BACKOFFS[attempt - 1])
                logger.info(
                    "buy 주문 재시도",
                    stock_code=stock_code,
                    quantity=quantity,
                    attempt=attempt + 1,
                    max_attempts=max_retries + 1,
                )
            try:
                result = await self._kis.buy_order(stock_code, quantity, order_price)
            except Exception as e:
                last_exc = e
                continue
            if result.is_success:
                return result
            last_result = result

        if last_result is not None:
            return last_result
        if last_exc is not None:
            raise last_exc
        # unreachable — for type checker
        return await self._kis.buy_order(stock_code, quantity, order_price)

    async def execute_order(
        self,
        strategy_type: str,
        stock_code: str,
        stock_name: str,
        side: str,
        quantity: int,
        price: int,
        ai_decision_id: str | None = None,
        estimated_price: int = 0,
        trading_mode: str = "mock",
        trade_reason: str | None = None,
        *,
        max_buy_retries: int = 0,
    ) -> Trade:
        order_price = self._normalize_limit_price(side, price)
        record_price = estimated_price if estimated_price > 0 else order_price

        if IS_DEV:
            logger.info(
                f"{side} 주문 [DRY RUN]",
                stock_code=stock_code,
                quantity=quantity,
                price=record_price,
                order_price=order_price,
            )
            trade = self._build_trade(
                strategy_type,
                stock_code,
                stock_name,
                side,
                quantity,
                record_price,
                ai_decision_id,
                status="simulated",
                kis_order_no="DRY_RUN",
                trading_mode=trading_mode,
                trade_reason=trade_reason,
            )
        else:
            logger.info(
                f"{side} 주문 실행",
                stock_code=stock_code,
                quantity=quantity,
                price=order_price,
            )
            if side == "buy":
                result = await self._buy_with_retry(stock_code, quantity, order_price, max_buy_retries)
            else:
                result = await self._kis.sell_order(stock_code, quantity, order_price)
            fill_price = record_price
            fill_quantity = quantity
            executed_at = datetime.now(timezone.utc)
            confirmed = False
            if result.is_success:
                if trading_mode == "mock":
                    # 모의투자: KIS가 개별 체결내역(output1)을 돌려주지 않아 매칭 불가.
                    # 접수 성공 = 즉시 체결 확정 (모의투자는 시장가 시뮬레이션이라 거의 항상 체결)
                    confirmed = True
                else:
                    fill_price, fill_quantity, executed_at, confirmed = await self._resolve_execution_fill(
                        result.order_no,
                        fallback_price=record_price,
                        fallback_quantity=quantity,
                    )
            if not result.is_success:
                status = "rejected"
            elif confirmed:
                status = "filled"
            else:
                status = "unconfirmed"
                logger.warning(
                    f"{side} 주문 체결 미확인 — unconfirmed로 기록",
                    stock_code=stock_code,
                    kis_order_no=result.order_no,
                    quantity=quantity,
                )
            trade = self._build_trade(
                strategy_type,
                stock_code,
                stock_name,
                side,
                fill_quantity,
                fill_price,
                ai_decision_id,
                status=status,
                kis_order_no=result.order_no,
                error_message=result.message if not result.is_success else None,
                executed_at=executed_at if result.is_success else None,
                trading_mode=trading_mode,
                trade_reason=trade_reason,
            )

        self._db.add(trade)
        await self._db.commit()
        await self._db.refresh(trade)
        # refresh()가 SELECT를 발화하며 새 read 트랜잭션을 열어 idle 상태로 둠.
        # 다음 매매가 같은 세션을 이어받으면 그 트랜잭션 시작 시각이 다음 trade.created_at 으로 박혀
        # reconciler age 계산을 왜곡한다. 즉시 commit 으로 정리.
        await self._db.commit()
        return trade

    def _build_trade(
        self,
        strategy_type: str,
        stock_code: str,
        stock_name: str,
        side: str,
        quantity: int,
        price: int,
        ai_decision_id: str | None,
        status: str,
        kis_order_no: str = "",
        error_message: str | None = None,
        executed_at: datetime | None = None,
        trading_mode: str = "mock",
        trade_reason: str | None = None,
    ) -> Trade:
        normalized_code = normalize_stock_code(stock_code)
        return Trade(
            stock_code=normalized_code,
            stock_name=stock_name,
            side=side,
            order_type="market" if price == 0 else "limit",
            quantity=quantity,
            price=price,
            total_amount=price * quantity,
            status=status,
            strategy_type=strategy_type,
            ai_decision_id=ai_decision_id,
            kis_order_no=kis_order_no,
            trade_reason=trade_reason,
            error_message=error_message,
            executed_at=executed_at if status != "rejected" else None,
            trading_mode=trading_mode,
        )
