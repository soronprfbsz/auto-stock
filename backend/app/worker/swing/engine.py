"""스윙 매매 엔진 — 공시 분석 → 매수 → 일일 청산 체크"""

import asyncio
from datetime import datetime, timedelta, timezone

import redis.asyncio as aioredis
import structlog
from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.disclosure.model import Disclosure
from app.api.portfolio.model import Holding
from app.api.trade.model import Trade
from app.common.telegram import send_telegram
from app.config import settings
from app.external.kis.auth import KisAuth, get_trading_mode
from app.external.kis.domestic_stock import KisDomesticStock
from app.external.kis.rest_client import KisRestClient
from app.worker.engine.executor.order_manager import OrderManager
from app.worker.engine.executor.portfolio import PortfolioManager
from app.worker.swing.analyzer import SwingAnalyzer
from app.worker.swing.collector import SwingDisclosureCollector

logger = structlog.get_logger()

KST = timezone(timedelta(hours=9))

SWING_MAX_HOLD_DAYS = 10
SWING_STOP_LOSS_PCT = -0.05
SWING_TAKE_PROFIT_PCT = 0.10
SWING_POSITION_RATIO = 0.10
SWING_MAX_HOLDINGS = 5
SWING_MIN_SCORE = 18


class SwingEngine:
    """공시 기반 스윙 매매 엔진"""

    def __init__(self, db: AsyncSession, redis_client: aioredis.Redis) -> None:
        self._db = db
        self._redis = redis_client
        self._is_running = False
        self._collector = SwingDisclosureCollector(db)
        self._analyzer = SwingAnalyzer()
        self._portfolio = PortfolioManager(db)
        self._order_manager: OrderManager | None = None
        self._buy_candidates: list[Disclosure] = []
        self._analysis_done_today: str = ""

    async def _init_kis(self) -> None:
        mode = await get_trading_mode(self._redis)
        auth = KisAuth(redis_client=self._redis, mode=mode)
        rest_client = KisRestClient(auth)
        kis_stock = KisDomesticStock(rest_client)
        self._order_manager = OrderManager(kis_stock, self._db)
        logger.info("스윙 엔진 KIS 초기화", mode=mode)

    async def start(self) -> None:
        self._is_running = True
        await self._init_kis()
        logger.info("스윙 엔진 시작")

        while self._is_running:
            try:
                now = datetime.now(KST)
                today = now.strftime("%Y-%m-%d")
                hour, minute = now.hour, now.minute

                # 16:00~16:05 — 공시 수집 + AI 분석 (1일 1회)
                if hour == 16 and minute < 5 and self._analysis_done_today != today:
                    await self._daily_analysis()
                    self._analysis_done_today = today
                    continue

                # 09:35~09:40 — 매수 후보 진입
                if hour == 9 and 35 <= minute < 40 and self._buy_candidates:
                    await self._execute_entries()
                    continue

                # 14:00~14:05 — 보유 종목 청산 체크
                if hour == 14 and minute < 5:
                    await self._check_exits()
                    await asyncio.sleep(300)
                    continue

                await asyncio.sleep(60)

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("스윙 엔진 오류", error=str(e))
                await asyncio.sleep(60)

    async def _daily_analysis(self) -> None:
        logger.info("스윙 일일 분석 시작")

        new_disclosures = await self._collector.collect_today()
        if not new_disclosures:
            logger.info("오늘 신규 공시 없음")
            return

        positive = [
            d for d in new_disclosures
            if not d.exclude_reason and SwingDisclosureCollector.is_positive_disclosure(d.report_nm)
        ]
        logger.info("긍정 공시 필터링", total=len(new_disclosures), positive=len(positive))

        if not positive:
            return

        candidates = []
        for d in positive:
            result = await self._analyzer.analyze(d)
            d.ai_score = result["total_score"]
            d.ai_sentiment = result["sentiment"]
            d.ai_reasoning = result["reasoning"]
            d.is_actionable = result["recommendation"] == "buy" and result["total_score"] >= SWING_MIN_SCORE

            if d.is_actionable:
                candidates.append(d)
                logger.info("스윙 매수 후보", stock_code=d.stock_code, corp_name=d.corp_name, score=d.ai_score)

        await self._db.commit()
        self._buy_candidates = candidates

        if candidates:
            msg = f"📋 스윙 매수 후보 {len(candidates)}건\n\n"
            for c in candidates:
                msg += f"• {c.corp_name}({c.stock_code}) — {c.report_nm[:30]}\n  점수: {c.ai_score}/25\n"
            await send_telegram(msg)

    async def _execute_entries(self) -> None:
        if not self._buy_candidates or not self._order_manager:
            return

        current_holdings = await self._portfolio.get_holdings_count()
        available_slots = SWING_MAX_HOLDINGS - current_holdings

        if available_slots <= 0:
            logger.info("스윙 보유 종목 수 제한 도달")
            return

        for candidate in self._buy_candidates[:available_slots]:
            existing = await self._portfolio.get_holding(candidate.stock_code)
            if existing:
                continue

            try:
                mode = await get_trading_mode(self._redis)
                auth = KisAuth(redis_client=self._redis, mode=mode)
                rest_client = KisRestClient(auth)
                kis_stock = KisDomesticStock(rest_client)
                price_data = await kis_stock.get_price(candidate.stock_code)
                current_price = price_data.current_price

                if current_price <= 0:
                    continue

                total_asset = await self._portfolio.get_total_asset()
                if total_asset <= 0:
                    total_asset = settings.mock_initial_capital
                max_amount = int(total_asset * SWING_POSITION_RATIO)
                quantity = max(1, max_amount // current_price)

                trade = await self._order_manager.execute_buy(
                    candidate.stock_code,
                    quantity, 0,
                    estimated_price=current_price,
                )
                if trade.status in ("filled", "simulated"):
                    await self._portfolio.update_after_buy(
                        candidate.stock_code, candidate.corp_name,
                        quantity, current_price,
                    )
                    logger.info("스윙 매수 체결", stock_code=candidate.stock_code, name=candidate.corp_name, quantity=quantity, price=current_price)
            except Exception as e:
                logger.error("스윙 매수 실패", stock_code=candidate.stock_code, error=str(e))

        self._buy_candidates.clear()

    async def _check_exits(self) -> None:
        if not self._order_manager:
            return

        result = await self._db.execute(select(Holding))
        holdings = list(result.scalars().all())

        for h in holdings:
            buy_trade = (await self._db.execute(
                select(Trade).where(
                    and_(
                        Trade.stock_code == h.stock_code,
                        Trade.side == "buy",
                        Trade.status == "filled",
                    )
                ).order_by(Trade.created_at.desc()).limit(1)
            )).scalar_one_or_none()

            if not buy_trade:
                continue

            days_held = (datetime.now(timezone.utc) - buy_trade.created_at).days

            try:
                mode = await get_trading_mode(self._redis)
                auth = KisAuth(redis_client=self._redis, mode=mode)
                rest_client = KisRestClient(auth)
                kis_stock = KisDomesticStock(rest_client)
                price_data = await kis_stock.get_price(h.stock_code)
                current_price = price_data.current_price

                if current_price <= 0:
                    continue

                pnl_pct = (current_price - h.average_buy_price) / h.average_buy_price
                sell_reason = None

                if pnl_pct <= SWING_STOP_LOSS_PCT:
                    sell_reason = f"손절 ({pnl_pct:.1%})"
                elif pnl_pct >= SWING_TAKE_PROFIT_PCT:
                    sell_reason = f"익절 ({pnl_pct:.1%})"
                elif days_held >= SWING_MAX_HOLD_DAYS:
                    sell_reason = f"기간 만료 ({days_held}일)"

                if sell_reason:
                    trade = await self._order_manager.execute_sell(
                        h.stock_code, h.quantity, 0,
                        estimated_price=current_price,
                    )
                    if trade.status in ("filled", "simulated"):
                        await self._portfolio.update_after_sell(h.stock_code, h.quantity, current_price)
                        logger.info("스윙 청산", stock_code=h.stock_code, reason=sell_reason, days=days_held, pnl=f"{pnl_pct:.1%}")
            except Exception as e:
                logger.error("스윙 청산 체크 실패", stock_code=h.stock_code, error=str(e))
