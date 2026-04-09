from datetime import datetime, timezone

import redis.asyncio as aioredis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.disclosure.model import Disclosure
from app.api.portfolio.model import Holding
from app.api.portfolio.repository import PortfolioRepository
from app.api.portfolio.schema import (
    BalanceItemResponse,
    BalanceResponse,
    HoldingDetailResponse,
    TodayTradesSummaryResponse,
)
from app.api.setting.repository import SettingRepository
from app.common.kis_factory import create_kis_stock
from app.common.stock_code import normalize_stock_code
from app.external.kis.auth import get_trading_mode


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

        # Holding 테이블에서 현재 모드의 holding 조회
        db_holdings: dict[str, Holding] = {}
        if db:
            holdings_result = await db.execute(select(Holding).where(Holding.trading_mode == mode))
            for h in holdings_result.scalars().all():
                db_holdings[h.stock_code] = h

        # KIS 잔고 기반 아이템
        kis_codes = {item.stock_code for item in balance.items}
        items = [
            BalanceItemResponse(
                stock_code=item.stock_code,
                stock_name=item.stock_name,
                strategy_type=db_holdings[item.stock_code].strategy_type if item.stock_code in db_holdings else None,
                quantity=item.quantity,
                average_price=item.average_price,
                current_price=item.current_price,
                eval_amount=item.eval_amount,
                profit_loss=item.profit_loss,
                profit_rate=item.profit_rate,
            )
            for item in balance.items
        ]

        # 모의투자 장중: KIS에 없지만 DB holding에 있는 종목 추가 (KIS 미반영 보완)
        # 장외 시간에는 KIS 잔고를 신뢰하고 DB-only 종목을 추가하지 않음
        from app.common.timezone import now_kst as _now_kst

        now_kst = _now_kst()
        now_min = now_kst.hour * 60 + now_kst.minute
        is_during_market = 9 * 60 <= now_min <= 15 * 60 + 30
        extra_purchase = 0
        extra_eval = 0
        if mode == "mock" and is_during_market:
            for code, h in db_holdings.items():
                if code not in kis_codes:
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

        return BalanceResponse(
            initial_capital=0,  # deprecated — 프론트에서 net_asset 기반 수익률 계산 권장
            deposit=balance.deposit,
            next_day_settlement_amount=balance.next_day_settlement_amount,
            d2_settlement_amount=balance.d2_settlement_amount,
            purchase_amount=balance.purchase_amount + extra_purchase,
            total_eval_amount=balance.total_eval_amount + extra_eval,
            total_profit_loss=balance.total_profit_loss,
            total_profit_rate=round((balance.total_profit_loss / balance.purchase_amount * 100), 2)
            if balance.purchase_amount > 0
            else 0.0,
            net_asset=balance.net_asset,
            items=items,
        )

    @staticmethod
    async def sync_holdings_with_kis(
        redis_client: aioredis.Redis,
        db: AsyncSession,
    ) -> dict:
        """KIS 잔고와 DB Holding 테이블 동기화. 잔존 데이터 정리."""
        import structlog

        logger = structlog.get_logger()
        mode = await get_trading_mode(redis_client)
        kis_stock = await create_kis_stock(redis_client)
        balance = await kis_stock.get_balance()

        kis_map = {normalize_stock_code(item.stock_code): item for item in balance.items}
        all_holdings = (await db.execute(select(Holding).where(Holding.trading_mode == mode))).scalars().all()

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
        db_map = {normalize_stock_code(h.stock_code): h for h in all_holdings}
        for code, item in kis_map.items():
            h = db_map.get(code)
            if h:
                if h.quantity != item.quantity or h.average_buy_price != item.average_price:
                    h.quantity = item.quantity
                    h.average_buy_price = item.average_price
                    h.stock_name = item.stock_name or h.stock_name
                    updated.append({"stock_code": code, "stock_name": item.stock_name})
                    logger.info("잔고 동기화: 수정", stock_code=code)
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
        redis_client: aioredis.Redis, db: AsyncSession | None = None
    ) -> TodayTradesSummaryResponse:
        """당일 체결 요약 — KIS API 우선, 결과 없으면 DB 폴백"""
        mode = await get_trading_mode(redis_client)
        # 1. KIS API 시도
        try:
            kis_stock = await create_kis_stock(redis_client)
            summary = await kis_stock.get_execution_summary()

            if summary.total_count > 0:
                # KIS realized_profit이 0이면 DB에서 보정
                profit = summary.realized_profit
                profit_rate = 0.0
                if profit == 0 and summary.sell_count > 0 and db:
                    profit, profit_rate = await PortfolioService._calc_realized_profit_from_db(db, mode)
                elif db:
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

        # 2. KIS 결과 없음 → DB 폴백
        if db:
            from app.api.trade.model import Trade
            from app.common.timezone import KST as _KST
            from app.worker.trading.executor.risk_manager import calculate_net_profit

            today_start = datetime.now(_KST).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
            # 오늘 체결 거래
            result = await db.execute(
                select(Trade).where(
                    Trade.status.in_(["filled", "simulated"]),
                    Trade.created_at >= today_start,
                    Trade.trading_mode == mode,
                )
            )
            today_trades = result.scalars().all()
            buy_count = sum(1 for t in today_trades if t.side == "buy")
            sell_count = sum(1 for t in today_trades if t.side == "sell")
            buy_amount = sum(t.total_amount for t in today_trades if t.side == "buy")
            sell_amount = sum(t.total_amount for t in today_trades if t.side == "sell")

            # 실현손익: 오늘 매도 건별로 해당 종목의 매수 평균가를 찾아 계산
            # 매수 평균가: 전체 기간 매수 거래에서 종목별 가중평균
            buy_avg_result = await db.execute(
                select(
                    Trade.stock_code,
                    func.sum(Trade.price * Trade.quantity).label("total_cost"),
                    func.sum(Trade.quantity).label("total_qty"),
                )
                .where(
                    Trade.side == "buy",
                    Trade.status.in_(["filled", "simulated"]),
                    Trade.trading_mode == mode,
                )
                .group_by(Trade.stock_code)
            )
            buy_avg_map: dict[str, float] = {}
            for row in buy_avg_result.all():
                if row.total_qty > 0:
                    buy_avg_map[row.stock_code] = float(row.total_cost / row.total_qty)

            realized_profit = 0
            total_cost_basis = 0.0
            for t in today_trades:
                if t.side == "sell":
                    avg_buy = buy_avg_map.get(t.stock_code, t.price)
                    realized_profit += calculate_net_profit(avg_buy, float(t.price), t.quantity)
                    total_cost_basis += avg_buy * t.quantity

            return TodayTradesSummaryResponse(
                buy_count=buy_count,
                sell_count=sell_count,
                buy_amount=buy_amount,
                sell_amount=sell_amount,
                total_count=buy_count + sell_count,
                realized_profit=int(realized_profit),
                realized_profit_rate=round(realized_profit / total_cost_basis * 100, 2)
                if total_cost_basis > 0
                else 0.0,
            )

        return TodayTradesSummaryResponse()

    @staticmethod
    async def get_recent_executions(
        redis_client: aioredis.Redis,
        db: AsyncSession | None = None,
    ) -> list["ExecutionResponse"]:
        """KIS 당일 체결 내역 + DB 전략 정보. KIS 없으면 DB 폴백."""
        from app.api.portfolio.schema import ExecutionResponse
        from app.api.trade.model import Trade

        mode = await get_trading_mode(redis_client)
        items: list[ExecutionResponse] = []

        # 1. KIS API 시도
        try:
            kis_stock = await create_kis_stock(redis_client)
            executions = await kis_stock.get_executions()

            if executions:
                # DB Trade에서 kis_order_no → strategy_type 매핑
                order_nos = [e.order_no for e in executions if e.order_no]
                strategy_map: dict[str, str] = {}
                if order_nos and db:
                    result = await db.execute(
                        select(Trade.kis_order_no, Trade.strategy_type).where(
                            Trade.kis_order_no.in_(order_nos),
                            Trade.strategy_type.isnot(None),
                            Trade.trading_mode == mode,
                        )
                    )
                    strategy_map = {r.kis_order_no: r.strategy_type for r in result.all()}

                # stock_code → strategy_type 폴백 (order_no 매칭 실패 시)
                stock_strategy_map: dict[str, str] = {}
                if db:
                    stock_codes = {e.stock_code for e in executions}
                    result = await db.execute(
                        select(Trade.stock_code, Trade.strategy_type)
                        .where(
                            Trade.stock_code.in_(stock_codes),
                            Trade.strategy_type.isnot(None),
                            Trade.trading_mode == mode,
                        )
                        .order_by(Trade.created_at.desc())
                    )
                    for r in result.all():
                        if r.stock_code not in stock_strategy_map:
                            stock_strategy_map[r.stock_code] = r.strategy_type

                from app.common.timezone import KST as _KST

                today_kst = datetime.now(_KST).strftime("%Y-%m-%d")

                for e in executions:
                    st = strategy_map.get(e.order_no) or stock_strategy_map.get(e.stock_code)
                    # KIS order_time은 HHMMSS(KST) → ISO datetime(UTC)로 변환
                    executed_at_str = ""
                    if e.order_time and len(e.order_time) >= 6:
                        try:
                            kst_dt = datetime.strptime(f"{today_kst} {e.order_time[:6]}", "%Y-%m-%d %H%M%S").replace(
                                tzinfo=_KST
                            )
                            executed_at_str = kst_dt.astimezone(timezone.utc).isoformat()
                        except ValueError:
                            executed_at_str = ""
                    items.append(
                        ExecutionResponse(
                            order_no=e.order_no,
                            stock_code=e.stock_code,
                            stock_name=e.stock_name,
                            strategy_type=st,
                            side=e.side,
                            quantity=e.quantity,
                            price=e.price,
                            total_amount=e.total_amount,
                            executed_at=executed_at_str,
                        )
                    )
                return items
        except Exception:
            pass

        # 2. DB 폴백
        if db:
            from app.common.timezone import KST as _KST

            today_start = datetime.now(_KST).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
            result = await db.execute(
                select(Trade)
                .where(
                    Trade.status.in_(["filled", "simulated"]),
                    Trade.created_at >= today_start,
                    Trade.trading_mode == mode,
                )
                .order_by(Trade.created_at.desc())
            )
            for t in result.scalars().all():
                items.append(
                    ExecutionResponse(
                        order_no=t.kis_order_no or "",
                        stock_code=t.stock_code,
                        stock_name=t.stock_name,
                        strategy_type=t.strategy_type,
                        side=t.side,
                        quantity=t.quantity,
                        price=t.price,
                        total_amount=t.total_amount,
                        executed_at=t.executed_at.isoformat()
                        if t.executed_at
                        else (t.created_at.isoformat() if t.created_at else ""),
                    )
                )

        return items

    @staticmethod
    async def _calc_realized_profit_from_db(db: AsyncSession, trading_mode: str = "mock") -> tuple[int, float]:
        """DB에서 오늘 매도 건의 실현손익/수익률 계산 (KIS rlzt_pfls 미제공 시 폴백)"""
        from app.api.trade.model import Trade
        from app.common.timezone import KST as _KST
        from app.worker.trading.executor.risk_manager import calculate_net_profit

        today_start = datetime.now(_KST).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
        today_sells = (
            (
                await db.execute(
                    select(Trade).where(
                        Trade.side == "sell",
                        Trade.status.in_(["filled", "simulated"]),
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

        buy_avg_result = await db.execute(
            select(
                Trade.stock_code,
                func.sum(Trade.price * Trade.quantity).label("total_cost"),
                func.sum(Trade.quantity).label("total_qty"),
            )
            .where(
                Trade.side == "buy",
                Trade.status.in_(["filled", "simulated"]),
                Trade.trading_mode == trading_mode,
            )
            .group_by(Trade.stock_code)
        )
        buy_avg_map: dict[str, float] = {}
        for row in buy_avg_result.all():
            if row.total_qty > 0:
                buy_avg_map[row.stock_code] = float(row.total_cost / row.total_qty)

        profit = 0
        total_cost_basis = 0.0
        for t in today_sells:
            avg_buy = buy_avg_map.get(t.stock_code, t.price)
            profit += calculate_net_profit(avg_buy, float(t.price), t.quantity)
            total_cost_basis += avg_buy * t.quantity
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

        if not balance.items:
            return []

        # 전략 설정에서 손절/익절 비율 로드
        repo = SettingRepository(db)
        strategy_cfg = await repo.find_active_strategy_config("strategy")
        cfg = strategy_cfg.config if strategy_cfg else {}
        stop_loss_pct = cfg.get("stop_loss_pct", -0.05)
        take_profit_pct = cfg.get("take_profit_pct", 0.10)

        # Holding 테이블에서 전략/매수일 매핑
        mode = await get_trading_mode(redis_client)
        holding_strategy_map: dict[str, str] = {}
        holding_created_map: dict[str, datetime] = {}
        holdings_result = await db.execute(select(Holding).where(Holding.trading_mode == mode))
        for h in holdings_result.scalars().all():
            holding_strategy_map[h.stock_code] = h.strategy_type
            holding_created_map[h.stock_code] = h.created_at

        # 종목별 공시 조회
        stock_codes = [item.stock_code for item in balance.items]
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
        for item in balance.items:
            disc = disc_map.get(item.stock_code)
            # 매수일: Disclosure.entered_at > Holding.created_at 순으로 fallback
            buy_dt = (disc.entered_at if disc and disc.entered_at else None) or holding_created_map.get(item.stock_code)
            days_held = (now - buy_dt).days if buy_dt else 0

            stop_price = int(item.average_price * (1 + stop_loss_pct))
            tp_price = int(item.average_price * (1 + take_profit_pct))

            result.append(
                HoldingDetailResponse(
                    stock_code=item.stock_code,
                    stock_name=item.stock_name,
                    strategy_type=holding_strategy_map.get(item.stock_code),
                    quantity=item.quantity,
                    average_price=item.average_price,
                    current_price=item.current_price,
                    eval_amount=item.eval_amount,
                    profit_loss=item.profit_loss,
                    profit_rate=item.profit_rate,
                    days_held=days_held,
                    exit_due_at=disc.exit_due_at.isoformat() if disc and disc.exit_due_at else None,
                    stop_loss_price=stop_price,
                    take_profit_price=tp_price,
                    event_type=disc.event_type if disc else None,
                    report_nm=disc.report_nm if disc else None,
                    ai_score=disc.ai_score if disc else None,
                    entered_at=buy_dt.isoformat() if buy_dt else None,
                )
            )
        return result
