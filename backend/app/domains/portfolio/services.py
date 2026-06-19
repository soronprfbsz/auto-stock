from datetime import datetime, timedelta, timezone

import redis.asyncio as aioredis
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.stock.code import normalize_stock_code
from app.domains.disclosure.models import Disclosure
from app.domains.disclosure.score_utils import normalize_score_100
from app.domains.portfolio.models import Holding
from app.domains.portfolio.repositories import PortfolioRepository
from app.domains.portfolio.schemas import (
    BalanceItemResponse,
    BalanceResponse,
    EquityCurvePoint,
    ExecutionResponse,
    HoldingDetailResponse,
    TodayTradesSummaryResponse,
)
from app.external.kis.auth import get_trading_mode
from app.external.kis.factory import create_kis_stock
from app.worker.trading.core.defaults import EXECUTED_TRADE_STATUSES

_EXEC_STATUSES = list(EXECUTED_TRADE_STATUSES)

logger = structlog.get_logger()


def _find_exact_quantity_subset(holdings: list[Holding], target_quantity: int) -> list[Holding] | None:
    """KIS 총수량과 정확히 일치하는 전략 holding 조합을 찾는다."""
    if target_quantity <= 0:
        return []
    matches: list[Holding] = []

    def _search(index: int, selected: list[Holding], quantity: int) -> bool:
        if quantity == target_quantity:
            matches.extend(selected)
            return True
        if quantity > target_quantity or index >= len(holdings):
            return False
        for idx in range(index, len(holdings)):
            if _search(idx + 1, [*selected, holdings[idx]], quantity + holdings[idx].quantity):
                return True
        return False

    return matches if _search(0, [], 0) else None


class PortfolioService:
    def __init__(self, db: AsyncSession, trading_mode: str = "mock") -> None:
        self._repo = PortfolioRepository(db, trading_mode=trading_mode)

    async def get_all(self) -> list[Holding]:
        return await self._repo.find_all()

    @staticmethod
    async def get_balance(redis_client: aioredis.Redis, db: AsyncSession | None = None) -> BalanceResponse:
        """계좌 잔고 조회 — KIS API 기반 + 모의투자 시 DB holding 병합"""
        mode = await get_trading_mode(redis_client)
        kis_stock = await create_kis_stock(redis_client)

        balance = await kis_stock.get_balance()
        # 가능수량=0인 종목은 이미 매도 체결됨 (결제 대기) → 제외
        balance.items = [item for item in balance.items if item.sellable_quantity > 0]

        # 주문가능현금 (별도 API). 실패 시 d2_settlement_amount로 fallback.
        try:
            orderable_cash = await kis_stock.get_orderable_cash()
        except Exception:
            orderable_cash = balance.d2_settlement_amount

        # 투자계좌 자산현황 (별도 API) — HTS "총자산"·"평가손익"과 일치하는 값.
        # 실패 시 inquire-balance 값을 fallback.
        try:
            account_asset = await kis_stock.get_account_balance()
        except Exception:
            account_asset = None

        # Holding 테이블에서 현재 모드의 holding 조회.
        # 한 종목을 여러 전략으로 보유할 수 있으므로 stock_code → [전략별 holding] 으로 모은다.
        db_holdings: dict[str, list[Holding]] = {}
        if db:
            holdings_result = await db.execute(select(Holding).where(Holding.trading_mode == mode))
            for h in holdings_result.scalars().all():
                db_holdings.setdefault(h.stock_code, []).append(h)

        # KIS 잔고 기반 아이템.
        # KIS는 종목당 1개의 합산 포지션만 주므로, DB에 전략별 holding이 있으면 그 종목을
        # 전략 수만큼 전개한다 (각 전략의 실제 매수 수량·평단 사용, 현재가는 KIS 공통).
        kis_codes = {item.stock_code for item in balance.items}
        items: list[BalanceItemResponse] = []
        for item in balance.items:
            strategy_holdings = db_holdings.get(item.stock_code)
            if strategy_holdings:
                for h in strategy_holdings:
                    qty = h.quantity
                    avg = int(h.average_buy_price)
                    cost = avg * qty
                    eval_amount = item.current_price * qty
                    profit_loss = eval_amount - cost
                    profit_rate = round(profit_loss / cost * 100, 2) if cost > 0 else 0.0
                    items.append(
                        BalanceItemResponse(
                            stock_code=item.stock_code,
                            stock_name=h.stock_name or item.stock_name,
                            strategy_type=h.strategy_type,
                            quantity=qty,
                            average_price=avg,
                            current_price=item.current_price,
                            eval_amount=eval_amount,
                            profit_loss=profit_loss,
                            profit_rate=profit_rate,
                        )
                    )
            else:
                # DB에 전략 정보 없음 → KIS 합산값 그대로 (전략 미상)
                items.append(
                    BalanceItemResponse(
                        stock_code=item.stock_code,
                        stock_name=item.stock_name,
                        strategy_type=None,
                        quantity=item.quantity,
                        average_price=item.average_price,
                        current_price=item.current_price,
                        eval_amount=item.eval_amount,
                        profit_loss=item.profit_loss,
                        profit_rate=item.profit_rate,
                    )
                )

        # 모의투자 장중: KIS에 없지만 DB holding에 있는 종목 추가 (KIS 미반영 보완)
        # 장외 시간에는 KIS 잔고를 신뢰하고 DB-only 종목을 추가하지 않음
        from app.common.market.timezone import now_kst as _now_kst

        now_kst = _now_kst()
        now_min = now_kst.hour * 60 + now_kst.minute
        is_during_market = 9 * 60 <= now_min <= 15 * 60 + 30
        extra_purchase = 0
        extra_eval = 0
        if mode == "mock" and is_during_market:
            for code, strategy_holdings in db_holdings.items():
                if code not in kis_codes:
                    for h in strategy_holdings:
                        cost = int(h.average_buy_price) * h.quantity
                        items.append(
                            BalanceItemResponse(
                                stock_code=h.stock_code,
                                stock_name=h.stock_name,
                                strategy_type=h.strategy_type,
                                quantity=h.quantity,
                                average_price=int(h.average_buy_price),
                                current_price=int(h.average_buy_price),
                                eval_amount=cost,
                                profit_loss=0,
                                profit_rate=0.0,
                            )
                        )
                        extra_purchase += cost
                        extra_eval += cost

        # 총자산·평가손익은 inquire-account-balance(HTS 일치) 우선, 없으면 보유종목 합산.
        # inquire-balance의 tot_evlu_amt는 미정산 매도대금까지 합산되어 부풀려진다.
        if account_asset and account_asset.total_asset_amount > 0:
            total_eval_amount = account_asset.total_asset_amount + extra_eval
            net_asset = account_asset.total_asset_amount + extra_eval
            total_profit_loss = account_asset.evaluation_profit_loss
            total_profit_rate = (
                round(account_asset.evaluation_profit_loss / account_asset.purchase_amount_total * 100, 2)
                if account_asset.purchase_amount_total > 0
                else 0.0
            )
            purchase_amount = account_asset.purchase_amount_total + extra_purchase
        else:
            holding_profit_loss = sum(item.profit_loss for item in items)
            holding_purchase_amount = sum(item.average_price * item.quantity for item in items)
            total_eval_amount = balance.total_eval_amount + extra_eval
            net_asset = balance.net_asset
            total_profit_loss = holding_profit_loss
            total_profit_rate = (
                round((holding_profit_loss / holding_purchase_amount * 100), 2) if holding_purchase_amount > 0 else 0.0
            )
            purchase_amount = balance.purchase_amount + extra_purchase

        return BalanceResponse(
            initial_capital=0,  # deprecated — 프론트에서 net_asset 기반 수익률 계산 권장
            deposit=balance.deposit,
            orderable_cash=orderable_cash,
            next_day_settlement_amount=balance.next_day_settlement_amount,
            d2_settlement_amount=balance.d2_settlement_amount,
            purchase_amount=purchase_amount,
            total_eval_amount=total_eval_amount,
            stock_eval_amount=balance.stock_eval_amount + extra_eval,
            total_profit_loss=total_profit_loss,
            total_profit_rate=total_profit_rate,
            net_asset=net_asset,
            items=items,
        )

    @staticmethod
    async def sync_holdings_with_kis(
        redis_client: aioredis.Redis,
        db: AsyncSession,
    ) -> dict:
        """KIS 잔고와 DB Holding 테이블 동기화. 잔존 데이터 정리."""
        mode = await get_trading_mode(redis_client)
        kis_stock = await create_kis_stock(redis_client)
        balance = await kis_stock.get_balance()

        kis_map = {normalize_stock_code(item.stock_code): item for item in balance.items}
        all_holdings = (await db.execute(select(Holding).where(Holding.trading_mode == mode))).scalars().all()

        # 평단 오염 방지: 최근 둘 이상 전략이 매수한 종목은 KIS 계좌 평단이 혼합돼 있어
        # 전략별 평단으로 부정확 → KIS 평단 덮어쓰기 스킵(전략별 체결 기반 평단 보존).
        from sqlalchemy import func as _func

        from app.domains.trade.models import Trade as _Trade

        _since = datetime.now(timezone.utc) - timedelta(days=30)
        multi_strategy_codes = {
            normalize_stock_code(c)
            for c in (
                await db.execute(
                    select(_Trade.stock_code)
                    .where(
                        _Trade.side == "buy",
                        _Trade.trading_mode == mode,
                        _Trade.strategy_type.isnot(None),
                        _Trade.created_at >= _since,
                    )
                    .group_by(_Trade.stock_code)
                    .having(_func.count(_func.distinct(_Trade.strategy_type)) > 1)
                )
            )
            .scalars()
            .all()
        }

        deleted = []
        updated = []
        added = []

        # DB에만 있고 KIS에 없음 → 삭제
        for h in all_holdings:
            code = normalize_stock_code(h.stock_code)
            if code not in kis_map:
                deleted.append({"stock_code": h.stock_code, "stock_name": h.stock_name})
                await db.delete(h)
                logger.info("잔고 동기화: 삭제", stock_code=code)

        # KIS에 있는 종목 → 수량/가격 보정 또는 신규 추가
        db_map: dict[str, list[Holding]] = {}
        for h in all_holdings:
            db_map.setdefault(normalize_stock_code(h.stock_code), []).append(h)
        for code, item in kis_map.items():
            holdings = db_map.get(code, [])
            if holdings:
                if len(holdings) == 1:
                    h = holdings[0]
                    if h.quantity != item.quantity or h.average_buy_price != item.average_price:
                        h.quantity = item.quantity
                        # 멀티 전략 종목은 KIS 혼합 평단으로 덮지 않고 전략별 평단 보존.
                        if code not in multi_strategy_codes:
                            h.average_buy_price = item.average_price
                        h.stock_name = item.stock_name or h.stock_name
                        updated.append({"stock_code": code, "stock_name": item.stock_name})
                        logger.info("잔고 동기화: 수정", stock_code=code, avg_preserved=code in multi_strategy_codes)
                else:
                    holdings_to_keep = holdings
                    total_db_quantity = sum(h.quantity for h in holdings)
                    if total_db_quantity != item.quantity:
                        exact_subset = _find_exact_quantity_subset(holdings, item.quantity)
                        if exact_subset is not None:
                            keep_ids = {id(h) for h in exact_subset}
                            for h in holdings:
                                if id(h) not in keep_ids:
                                    deleted.append({"stock_code": h.stock_code, "stock_name": h.stock_name})
                                    await db.delete(h)
                                    logger.info(
                                        "잔고 동기화: 복수 전략 stale holding 삭제",
                                        stock_code=code,
                                        strategy_type=h.strategy_type,
                                    )
                            holdings_to_keep = exact_subset
                    for h in holdings_to_keep:
                        if item.stock_name and h.stock_name != item.stock_name:
                            h.stock_name = item.stock_name
                            updated.append({"stock_code": code, "stock_name": item.stock_name})
                    if total_db_quantity != item.quantity and holdings_to_keep is holdings:
                        logger.warning(
                            "잔고 동기화: 복수 전략 수량 불일치 보존",
                            stock_code=code,
                            kis_quantity=item.quantity,
                            db_quantity=total_db_quantity,
                            strategies={h.strategy_type: h.quantity for h in holdings},
                        )
            else:
                db.add(
                    Holding(
                        stock_code=code,
                        stock_name=item.stock_name,
                        strategy_type="unknown",
                        quantity=item.quantity,
                        average_buy_price=item.average_price,
                        trading_mode=mode,
                    )
                )
                added.append({"stock_code": code, "stock_name": item.stock_name})
                logger.info("잔고 동기화: 추가", stock_code=code)

        await db.commit()
        return {
            "mode": mode,
            "deleted": deleted,
            "updated": updated,
            "added": added,
            "kis_holdings": len(kis_map),
            "db_holdings_before": len(all_holdings),
        }

    @staticmethod
    async def get_today_trades(
        redis_client: aioredis.Redis,
        db: AsyncSession | None = None,
    ) -> TodayTradesSummaryResponse:
        """당일 체결 요약 — 실전: KIS 단일 소스, 모의: KIS 우선 + DB 폴백."""
        mode = await get_trading_mode(redis_client)
        kis_stock = await create_kis_stock(redis_client)

        try:
            summary = await kis_stock.get_execution_summary()
            if summary.total_count > 0:
                profit = summary.realized_profit
                profit_rate = 0.0
                if db:
                    if profit == 0 and summary.sell_count > 0:
                        profit, profit_rate = await PortfolioService._calc_realized_profit_from_db(db, mode)
                    else:
                        _, profit_rate = await PortfolioService._calc_realized_profit_from_db(db, mode)
                return TodayTradesSummaryResponse(
                    buy_count=summary.buy_count,
                    sell_count=summary.sell_count,
                    buy_amount=summary.buy_amount,
                    sell_amount=summary.sell_amount,
                    total_count=summary.total_count,
                    realized_profit=profit,
                    realized_profit_rate=profit_rate,
                )
        except Exception:
            pass

        # 모의투자: KIS 결과 없으면 DB 폴백 (모의 KIS는 체결 반영 지연)
        if mode == "mock" and db:
            return await PortfolioService._today_trades_from_db(db, mode)

        return TodayTradesSummaryResponse()

    @staticmethod
    async def _today_trades_from_db(
        db: AsyncSession,
        mode: str,
    ) -> TodayTradesSummaryResponse:
        """DB Trade 기반 당일 체결 요약 (모의투자 폴백용)."""
        from app.common.market.timezone import KST as _KST
        from app.domains.trade.models import Trade

        today_start = datetime.now(_KST).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
        result = await db.execute(
            select(Trade).where(
                Trade.status.in_(_EXEC_STATUSES),
                Trade.created_at >= today_start,
                Trade.trading_mode == mode,
            )
        )
        today_trades = result.scalars().all()
        buy_count = sum(1 for t in today_trades if t.side == "buy")
        sell_count = sum(1 for t in today_trades if t.side == "sell")
        buy_amount = sum(t.total_amount for t in today_trades if t.side == "buy")
        sell_amount = sum(t.total_amount for t in today_trades if t.side == "sell")

        realized_profit, profit_rate = await PortfolioService._calc_realized_profit_from_db(db, mode)

        return TodayTradesSummaryResponse(
            buy_count=buy_count,
            sell_count=sell_count,
            buy_amount=buy_amount,
            sell_amount=sell_amount,
            total_count=buy_count + sell_count,
            realized_profit=int(realized_profit),
            realized_profit_rate=profit_rate,
        )

    @staticmethod
    async def get_recent_executions(
        redis_client: aioredis.Redis,
        db: AsyncSession | None = None,
    ) -> list[ExecutionResponse]:
        """KIS 당일 체결 내역 — 실전: KIS 단일 소스, 모의: KIS 우선 + DB 폴백."""
        from app.domains.trade.models import Trade

        mode = await get_trading_mode(redis_client)
        kis_stock = await create_kis_stock(redis_client)

        try:
            executions = await kis_stock.get_executions()
        except Exception:
            executions = []

        items: list[ExecutionResponse] = []
        if not executions:
            # 모의투자: KIS 체결 반영 지연 → DB 폴백
            if mode == "mock" and db:
                return await PortfolioService._recent_executions_from_db(db, mode)
            return items

        # DB Trade에서 kis_order_no → (strategy_type, trade_reason) 매핑
        order_nos = [e.order_no for e in executions if e.order_no]
        order_trade_map: dict[str, tuple[str | None, str | None]] = {}
        if order_nos and db:
            result = await db.execute(
                select(Trade.kis_order_no, Trade.strategy_type, Trade.trade_reason).where(
                    Trade.kis_order_no.in_(order_nos),
                    Trade.trading_mode == mode,
                )
            )
            order_trade_map = {
                r.kis_order_no: (r.strategy_type, r.trade_reason) for r in result.all() if r.kis_order_no
            }

        # stock_code → (strategy_type, trade_reason) 폴백 (order_no 매칭 실패 시)
        stock_trade_map: dict[str, tuple[str | None, str | None]] = {}
        if db:
            stock_codes = {e.stock_code for e in executions}
            result = await db.execute(
                select(Trade.stock_code, Trade.strategy_type, Trade.trade_reason)
                .where(
                    Trade.stock_code.in_(stock_codes),
                    Trade.trading_mode == mode,
                )
                .order_by(Trade.created_at.desc())
            )
            for r in result.all():
                if r.stock_code not in stock_trade_map:
                    stock_trade_map[r.stock_code] = (r.strategy_type, r.trade_reason)

        # 매도 체결의 실현손익 맵 (kis_order_no 기준, 전략별 FIFO)
        pnl_by_order_no: dict[str, dict] = {}
        if db:
            from app.domains.trade.services import TradeService

            sell_codes = {e.stock_code for e in executions if e.side == "sell"}
            _, pnl_by_order_no = await TradeService(db, trading_mode=mode).compute_sell_pnl(sell_codes)

        from app.common.market.timezone import KST as _KST

        today_kst = datetime.now(_KST).strftime("%Y-%m-%d")

        for e in executions:
            st, reason = order_trade_map.get(e.order_no) or stock_trade_map.get(e.stock_code) or (None, None)
            executed_at_str = ""
            if e.order_time and len(e.order_time) >= 6:
                try:
                    kst_dt = datetime.strptime(f"{today_kst} {e.order_time[:6]}", "%Y-%m-%d %H%M%S").replace(
                        tzinfo=_KST
                    )
                    executed_at_str = kst_dt.astimezone(timezone.utc).isoformat()
                except ValueError:
                    executed_at_str = ""
            pnl = pnl_by_order_no.get(e.order_no) if e.side == "sell" else None
            items.append(
                ExecutionResponse(
                    order_no=e.order_no,
                    stock_code=e.stock_code,
                    stock_name=e.stock_name,
                    strategy_type=st,
                    trade_reason=reason,
                    side=e.side,
                    quantity=e.quantity,
                    price=e.price,
                    total_amount=e.total_amount,
                    executed_at=executed_at_str,
                    realized_profit=pnl["profit"] if pnl else None,
                    realized_profit_rate=round(pnl["rate"] * 100, 2) if pnl else None,
                )
            )
        return items

    @staticmethod
    async def _recent_executions_from_db(
        db: AsyncSession,
        mode: str,
    ) -> list[ExecutionResponse]:
        """DB Trade 기반 당일 체결 내역 (모의투자 폴백용)."""
        from app.common.market.timezone import KST as _KST
        from app.domains.trade.models import Trade

        today_start = datetime.now(_KST).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
        result = await db.execute(
            select(Trade)
            .where(
                Trade.status.in_(_EXEC_STATUSES),
                Trade.created_at >= today_start,
                Trade.trading_mode == mode,
            )
            .order_by(Trade.created_at.desc())
        )
        trades = list(result.scalars().all())

        # 매도 거래의 실현손익 맵 (trade.id 기준, 전략별 FIFO)
        from app.domains.trade.services import TradeService

        sell_codes = {t.stock_code for t in trades if t.side == "sell"}
        pnl_by_trade_id, _ = await TradeService(db, trading_mode=mode).compute_sell_pnl(sell_codes)

        items: list[ExecutionResponse] = []
        for t in trades:
            pnl = pnl_by_trade_id.get(t.id) if t.side == "sell" else None
            items.append(
                ExecutionResponse(
                    order_no=t.kis_order_no or "",
                    stock_code=t.stock_code,
                    stock_name=t.stock_name,
                    strategy_type=t.strategy_type,
                    trade_reason=t.trade_reason,
                    side=t.side,
                    quantity=t.quantity,
                    price=t.price,
                    total_amount=t.total_amount,
                    executed_at=t.executed_at.isoformat()
                    if t.executed_at
                    else (t.created_at.isoformat() if t.created_at else ""),
                    realized_profit=pnl["profit"] if pnl else None,
                    realized_profit_rate=round(pnl["rate"] * 100, 2) if pnl else None,
                )
            )
        return items

    @staticmethod
    async def _calc_realized_profit_from_db(db: AsyncSession, trading_mode: str = "mock") -> tuple[int, float]:
        """DB에서 오늘 매도 건의 실현손익/수익률 계산 (KIS rlzt_pfls 미제공 시 폴백)

        trade 도메인의 LIFO 매칭(_lifo_match)을 재사용하여 "오늘 종목별 손익"
        위젯과 같은 기준으로 계산한다. 이전 WAC(이동평균) 방식은 미체결/고아
        매수가 남아 있으면 평단에 섞여 손익이 부풀려졌다(2026-06-11 테스:
        고아 10주@139,200이 평단을 148,971로 깎아 +28,684가 +126,413으로 표시
        → 오늘 손익 카드 +34,767 vs 종목별 합계 -62,962 불일치).
        """
        from app.common.market.timezone import KST as _KST
        from app.domains.trade.models import Trade
        from app.domains.trade.services import TradeService

        today_start = datetime.now(_KST).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
        today_sells = (
            (
                await db.execute(
                    select(Trade).where(
                        Trade.side == "sell",
                        Trade.status.in_(_EXEC_STATUSES),
                        Trade.created_at >= today_start,
                        Trade.trading_mode == trading_mode,
                    )
                )
            )
            .scalars()
            .all()
        )

        if not today_sells:
            return 0, 0.0

        today_sell_ids = {t.id for t in today_sells}
        stock_codes = {t.stock_code for t in today_sells}
        all_trades = (
            (
                await db.execute(
                    select(Trade)
                    .where(
                        Trade.stock_code.in_(stock_codes),
                        Trade.status.in_(_EXEC_STATUSES),
                        Trade.trading_mode == trading_mode,
                    )
                    .order_by(Trade.created_at.asc())
                )
            )
            .scalars()
            .all()
        )

        matches = TradeService._lifo_match(list(all_trades))
        today_matches = [m for m in matches if m.get("sell_trade_id") in today_sell_ids]
        profit = sum(m["profit"] for m in today_matches)
        total_cost_basis = sum(m["buy_price"] * m["quantity"] for m in today_matches)

        profit_rate = round(profit / total_cost_basis * 100, 2) if total_cost_basis > 0 else 0.0
        return int(profit), profit_rate

    @staticmethod
    async def get_holdings_detail(
        db: AsyncSession,
        redis_client: aioredis.Redis,
    ) -> list[HoldingDetailResponse]:
        """보유종목 상세 — KIS 잔고 + 공시/청산 조건"""
        kis_stock = await create_kis_stock(redis_client)
        balance = await kis_stock.get_balance()
        # 가능수량=0인 종목은 이미 매도 체결됨 (결제 대기) → 제외
        balance.items = [item for item in balance.items if item.sellable_quantity > 0]

        if not balance.items:
            return []

        # Holding 테이블에서 전략/매수일 매핑.
        # 한 종목을 여러 전략으로 보유할 수 있으므로 stock_code → [전략별 holding] 으로 모은다
        # (대시보드 /balance 와 동일한 전략별 분리 로직).
        mode = await get_trading_mode(redis_client)
        db_holdings: dict[str, list[Holding]] = {}
        holdings_result = await db.execute(select(Holding).where(Holding.trading_mode == mode))
        for h in holdings_result.scalars().all():
            db_holdings.setdefault(h.stock_code, []).append(h)

        # 종목별 최근 매수 사유 조회
        from app.domains.trade.models import Trade

        stock_codes = [item.stock_code for item in balance.items]
        trade_result = await db.execute(
            select(Trade.stock_code, Trade.trade_reason)
            .where(
                Trade.stock_code.in_(stock_codes),
                Trade.side == "buy",
                Trade.trading_mode == mode,
                Trade.trade_reason.isnot(None),
            )
            .order_by(Trade.created_at.desc())
        )
        reason_map: dict[str, str] = {}
        for r in trade_result.all():
            if r.stock_code not in reason_map and r.trade_reason:
                reason_map[r.stock_code] = r.trade_reason

        # 종목별 공시 조회
        disclosures_result = await db.execute(
            select(Disclosure)
            .where(
                Disclosure.stock_code.in_(stock_codes),
                Disclosure.entered_at.isnot(None),
                Disclosure.trading_mode == mode,
            )
            .order_by(Disclosure.entered_at.desc())
        )
        disc_map: dict[str, Disclosure] = {}
        for d in disclosures_result.scalars().all():
            if d.stock_code not in disc_map:
                disc_map[d.stock_code] = d

        now = datetime.now(timezone.utc)
        result = []
        # KIS는 종목당 1개의 합산 포지션만 주므로, DB에 전략별 holding이 있으면 그 종목을
        # 전략 수만큼 전개한다 (각 전략의 실제 매수 수량·평단 사용, 현재가는 KIS 공통).
        for item in balance.items:
            disc = disc_map.get(item.stock_code)
            reason = reason_map.get(item.stock_code)
            strategy_holdings = db_holdings.get(item.stock_code)
            if strategy_holdings:
                for h in strategy_holdings:
                    qty = h.quantity
                    avg = int(h.average_buy_price)
                    cost = avg * qty
                    eval_amount = item.current_price * qty
                    profit_loss = eval_amount - cost
                    profit_rate = round(profit_loss / cost * 100, 2) if cost > 0 else 0.0
                    # 매수일: Disclosure.entered_at > Holding.created_at 순으로 fallback
                    buy_dt = (disc.entered_at if disc and disc.entered_at else None) or h.created_at
                    days_held = (now - buy_dt).days if buy_dt else 0
                    result.append(
                        HoldingDetailResponse(
                            stock_code=item.stock_code,
                            stock_name=h.stock_name or item.stock_name,
                            strategy_type=h.strategy_type,
                            trade_reason=reason,
                            quantity=qty,
                            average_price=avg,
                            current_price=item.current_price,
                            eval_amount=eval_amount,
                            profit_loss=profit_loss,
                            profit_rate=profit_rate,
                            days_held=days_held,
                            exit_due_at=disc.exit_due_at.isoformat() if disc and disc.exit_due_at else None,
                            event_type=disc.event_type if disc else None,
                            report_nm=disc.report_nm if disc else None,
                            ai_score=normalize_score_100(disc.ai_score, disc.entry_score) if disc else None,
                            entered_at=buy_dt.isoformat() if buy_dt else None,
                        )
                    )
            else:
                # DB에 전략 정보 없음 → KIS 합산값 그대로 (전략 미상)
                buy_dt = disc.entered_at if disc and disc.entered_at else None
                days_held = (now - buy_dt).days if buy_dt else 0
                result.append(
                    HoldingDetailResponse(
                        stock_code=item.stock_code,
                        stock_name=item.stock_name,
                        strategy_type=None,
                        trade_reason=reason,
                        quantity=item.quantity,
                        average_price=item.average_price,
                        current_price=item.current_price,
                        eval_amount=item.eval_amount,
                        profit_loss=item.profit_loss,
                        profit_rate=item.profit_rate,
                        days_held=days_held,
                        exit_due_at=disc.exit_due_at.isoformat() if disc and disc.exit_due_at else None,
                        event_type=disc.event_type if disc else None,
                        report_nm=disc.report_nm if disc else None,
                        ai_score=normalize_score_100(disc.ai_score, disc.entry_score) if disc else None,
                        entered_at=buy_dt.isoformat() if buy_dt else None,
                    )
                )
        return result

    @staticmethod
    async def _get_current_net_asset(redis_client: aioredis.Redis, db: AsyncSession | None) -> int:
        """현재 net_asset 조회 — 기존 get_balance 응답 재사용."""
        balance = await PortfolioService.get_balance(redis_client, db)
        return int(balance.net_asset)

    @staticmethod
    async def get_equity_curve(
        redis_client: aioredis.Redis,
        db: AsyncSession,
        days: int = 30,
    ) -> list[EquityCurvePoint]:
        """일별 실현손익 기반 net-asset 시뮬레이션.

        net_asset(day=N-k) = net_asset(today) - Σ_{t > day} realized_profit(t).

        Why: 이전엔 (sell_total - buy_total)을 자산변동으로 썼지만, 매수일에 현금이 나가도
        같은 가치의 주식이 들어오므로 net asset은 거의 불변이다. 매수=하락/매도=상승으로 잡혀
        실제는 우하향이어도 차트가 출렁였다. FIFO 매칭된 실현손익(get_daily_pnl)을 쓰면
        실제 자산 흐름과 일치한다. 미실현 변동·입출금은 무시(Phase 1 단순화).
        """
        from app.common.market.timezone import KST
        from app.domains.trade.services import TradeService

        now_kst = datetime.now(KST)
        today_kst = now_kst.replace(hour=0, minute=0, second=0, microsecond=0)

        current_net = await PortfolioService._get_current_net_asset(redis_client, db)

        # 모드 파악 — trading_mode별로 trade 필터링
        mode = await get_trading_mode(redis_client)
        daily_pnl_rows = await TradeService(db, trading_mode=mode).get_daily_pnl(days) if db else []
        daily_profit: dict[str, int] = {row["date"]: int(row.get("profit", 0)) for row in daily_pnl_rows}

        # walk today → oldest, subtract each day's realized profit as we step backward
        points: list[EquityCurvePoint] = []
        asset_at_day_end = current_net
        for k in range(days):
            day = today_kst - timedelta(days=k)
            key = day.strftime("%Y-%m-%d")
            points.append(EquityCurvePoint(date=key, net_asset=int(asset_at_day_end)))
            asset_at_day_end -= daily_profit.get(key, 0)

        points.reverse()  # oldest → today
        return points
