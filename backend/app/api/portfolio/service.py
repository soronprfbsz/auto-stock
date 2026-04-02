from datetime import datetime, timezone

import redis.asyncio as aioredis
from sqlalchemy import select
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
from app.config import settings
from app.external.kis.auth import KisAuth, get_trading_mode
from app.external.kis.domestic_stock import KisDomesticStock
from app.external.kis.rest_client import KisRestClient


class PortfolioService:
    def __init__(self, db: AsyncSession) -> None:
        self._repo = PortfolioRepository(db)

    async def get_all(self) -> list[Holding]:
        return await self._repo.find_all()

    @staticmethod
    async def get_balance(redis_client: aioredis.Redis, db: AsyncSession | None = None) -> BalanceResponse:
        """KIS API를 통해 계좌 잔고 조회 (현재 거래 모드 기반)"""
        mode = await get_trading_mode(redis_client)
        auth = KisAuth(redis_client=redis_client, mode=mode)
        rest_client = KisRestClient(auth)
        kis_stock = KisDomesticStock(rest_client)

        balance = await kis_stock.get_balance()
        initial_capital = (
            settings.real_initial_capital if mode == "real"
            else settings.mock_initial_capital
        )

        # Holding 테이블에서 strategy_type 매핑
        holding_strategy_map: dict[str, str] = {}
        if db:
            holdings_result = await db.execute(select(Holding))
            for h in holdings_result.scalars().all():
                holding_strategy_map[h.stock_code] = h.strategy_type

        return BalanceResponse(
            initial_capital=initial_capital,
            deposit=balance.deposit,
            purchase_amount=balance.purchase_amount,
            total_eval_amount=balance.total_eval_amount,
            total_profit_loss=balance.total_profit_loss,
            net_asset=balance.net_asset,
            items=[
                BalanceItemResponse(
                    stock_code=item.stock_code,
                    stock_name=item.stock_name,
                    strategy_type=holding_strategy_map.get(item.stock_code),
                    quantity=item.quantity,
                    average_price=item.average_price,
                    current_price=item.current_price,
                    eval_amount=item.eval_amount,
                    profit_loss=item.profit_loss,
                    profit_rate=item.profit_rate,
                )
                for item in balance.items
            ],
        )

    @staticmethod
    async def get_today_trades(redis_client: aioredis.Redis, db: AsyncSession | None = None) -> TodayTradesSummaryResponse:
        """당일 체결 요약 — DB 우선, 폴백 KIS API"""
        from app.api.trade.model import Trade
        from app.common.timezone import KST as _KST

        # DB에서 오늘 체결 조회 (simulated 포함)
        if db:
            today_start = datetime.now(_KST).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
            result = await db.execute(
                select(Trade).where(
                    Trade.status.in_(["filled", "simulated"]),
                    Trade.created_at >= today_start,
                )
            )
            trades = result.scalars().all()
            buy_count = sum(1 for t in trades if t.side == "buy")
            sell_count = sum(1 for t in trades if t.side == "sell")
            buy_amount = sum(t.total_amount for t in trades if t.side == "buy")
            sell_amount = sum(t.total_amount for t in trades if t.side == "sell")

            # 오늘 실현손익: 매도 거래별 (매도가 - 매수평균가) × 수량
            # 매수평균가는 같은 종목 매수 거래에서 계산
            buy_avg: dict[str, float] = {}
            for t in trades:
                if t.side == "buy" and t.quantity > 0:
                    buy_avg[t.stock_code] = t.price
            realized_profit = 0
            for t in trades:
                if t.side == "sell":
                    avg = buy_avg.get(t.stock_code, t.price)
                    realized_profit += (t.price - avg) * t.quantity

            return TodayTradesSummaryResponse(
                buy_count=buy_count, sell_count=sell_count,
                buy_amount=buy_amount, sell_amount=sell_amount,
                total_count=buy_count + sell_count,
                realized_profit=int(realized_profit),
            )

        # 폴백: KIS API
        mode = await get_trading_mode(redis_client)
        auth = KisAuth(redis_client=redis_client, mode=mode)
        kis_stock = KisDomesticStock(KisRestClient(auth))
        executions = await kis_stock.get_executions()
        buy_count = sum(1 for e in executions if e.side == "buy")
        sell_count = sum(1 for e in executions if e.side == "sell")
        buy_amount = sum(e.total_amount for e in executions if e.side == "buy")
        sell_amount = sum(e.total_amount for e in executions if e.side == "sell")
        return TodayTradesSummaryResponse(
            buy_count=buy_count, sell_count=sell_count,
            buy_amount=buy_amount, sell_amount=sell_amount,
            total_count=buy_count + sell_count,
        )

    @staticmethod
    async def get_holdings_detail(
        db: AsyncSession, redis_client: aioredis.Redis,
    ) -> list[HoldingDetailResponse]:
        """보유종목 상세 — KIS 잔고 + 공시/청산 조건"""
        mode = await get_trading_mode(redis_client)
        auth = KisAuth(redis_client=redis_client, mode=mode)
        kis_stock = KisDomesticStock(KisRestClient(auth))
        balance = await kis_stock.get_balance()

        if not balance.items:
            return []

        # 전략 설정에서 손절/익절 비율 로드
        repo = SettingRepository(db)
        strategy_cfg = await repo.find_active_strategy_config("strategy")
        cfg = strategy_cfg.config if strategy_cfg else {}
        stop_loss_pct = cfg.get("stop_loss_pct", -0.05)
        take_profit_pct = cfg.get("take_profit_pct", 0.10)

        # Holding 테이블에서 전략 매핑
        holding_strategy_map: dict[str, str] = {}
        holdings_result = await db.execute(select(Holding))
        for h in holdings_result.scalars().all():
            holding_strategy_map[h.stock_code] = h.strategy_type

        # 종목별 공시 조회
        stock_codes = [item.stock_code for item in balance.items]
        disclosures_result = await db.execute(
            select(Disclosure).where(
                Disclosure.stock_code.in_(stock_codes),
                Disclosure.entered_at.isnot(None),
            ).order_by(Disclosure.entered_at.desc())
        )
        disc_map: dict[str, Disclosure] = {}
        for d in disclosures_result.scalars().all():
            if d.stock_code not in disc_map:
                disc_map[d.stock_code] = d

        now = datetime.now(timezone.utc)
        result = []
        for item in balance.items:
            disc = disc_map.get(item.stock_code)
            days_held = 0
            if disc and disc.entered_at:
                days_held = (now - disc.entered_at).days

            stop_price = int(item.average_price * (1 + stop_loss_pct))
            tp_price = int(item.average_price * (1 + take_profit_pct))

            result.append(HoldingDetailResponse(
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
                entered_at=disc.entered_at.isoformat() if disc and disc.entered_at else None,
            ))
        return result
