"""스윙 매매 엔진 — 공시 분석 → 매수 → 일일 청산 체크"""

import asyncio
from datetime import datetime, timedelta, timezone

import redis.asyncio as aioredis
import structlog
from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.disclosure.model import Disclosure
from app.api.portfolio.model import Holding
from app.api.setting.repository import SettingRepository
from app.api.trade.model import Trade
from app.common.telegram import send_telegram
from app.config import settings
from app.external.kis.auth import KisAuth, get_trading_mode
from app.external.kis.domestic_stock import KisDomesticStock
from app.external.kis.rest_client import KisRestClient
from app.worker.engine.executor.order_manager import OrderManager
from app.worker.engine.executor.portfolio import PortfolioManager
from app.worker.engine.executor.risk_manager import RiskManager
from app.worker.swing.analyzer import SwingAnalyzer
from app.worker.swing.collector import SwingDisclosureCollector

logger = structlog.get_logger()

KST = timezone(timedelta(hours=9))

# 기본값 (DB 설정이 없을 때 폴백)
_DEFAULTS = {
    "max_hold_days": 10,
    "stop_loss_pct": -0.05,
    "take_profit_pct": 0.10,
    "position_ratio": 0.10,
    "max_holdings": 5,
    "min_ai_score": 18,
    "gap_limit_pct": 0.08,
}


# 한국 고정 공휴일 (월-일, 매년 반복)
_KR_HOLIDAYS = {
    (1, 1), (3, 1), (5, 5), (6, 6), (8, 15), (10, 3), (10, 9), (12, 25),
}


def _business_days_between(start: datetime, end: datetime) -> int:
    """두 날짜 사이 거래일 수 (주말 + 한국 고정 공휴일 제외)"""
    days = 0
    current = start.date()
    end_date = end.date()
    while current < end_date:
        current += timedelta(days=1)
        if current.weekday() >= 5:
            continue
        if (current.month, current.day) in _KR_HOLIDAYS:
            continue
        days += 1
    return days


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
        self._risk_manager: RiskManager | None = None
        self._analysis_done_today: str = ""

        # DB에서 로드되는 설정 (start에서 초기화)
        self._cfg = dict(_DEFAULTS)

    async def _load_config(self) -> None:
        """DB에서 활성 swing_strategy 설정 로드"""
        repo = SettingRepository(self._db)
        strategy_cfg = await repo.find_active_strategy_config("strategy")
        if strategy_cfg and strategy_cfg.config:
            for key in _DEFAULTS:
                val = strategy_cfg.config.get(key)
                if val is not None:
                    self._cfg[key] = val
            logger.info("스윙 설정 로드", config=self._cfg)

        # 리스크 매니저도 로드
        risk_cfg = await repo.find_active_strategy_config("risk")
        risk_config = risk_cfg.config if risk_cfg else {}
        self._risk_manager = RiskManager(risk_config)

    async def _init_kis(self) -> None:
        mode = await get_trading_mode(self._redis)
        auth = KisAuth(redis_client=self._redis, mode=mode)
        rest_client = KisRestClient(auth)
        kis_stock = KisDomesticStock(rest_client)
        self._order_manager = OrderManager(kis_stock, self._db)
        logger.info("스윙 엔진 KIS 초기화", mode=mode)

    async def _get_kis_stock(self) -> KisDomesticStock:
        """현재가 조회용 KIS 클라이언트"""
        mode = await get_trading_mode(self._redis)
        auth = KisAuth(redis_client=self._redis, mode=mode)
        return KisDomesticStock(KisRestClient(auth))

    async def start(self) -> None:
        self._is_running = True
        await self._init_kis()
        await self._load_config()
        logger.info("스윙 엔진 시작")

        while self._is_running:
            try:
                now = datetime.now(KST)
                today = now.strftime("%Y-%m-%d")
                hour, minute = now.hour, now.minute

                if hour == 16 and minute < 5 and self._analysis_done_today != today:
                    await self._daily_analysis()
                    self._analysis_done_today = today
                    continue

                if hour == 9 and 35 <= minute < 40:
                    await self._execute_entries()
                    continue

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

        min_score = self._cfg["min_ai_score"]
        candidates = []
        for d in positive:
            result = await self._analyzer.analyze(d)
            d.ai_score = result["total_score"]
            d.ai_sentiment = result["sentiment"]
            d.ai_reasoning = result["reasoning"]
            d.is_actionable = result["total_score"] >= min_score

            if d.is_actionable:
                candidates.append(d)
                logger.info("스윙 매수 후보", stock_code=d.stock_code, corp_name=d.corp_name, score=d.ai_score)

        await self._db.commit()

        if candidates:
            msg = f"📋 스윙 매수 후보 {len(candidates)}건\n\n"
            for c in candidates:
                msg += f"• {c.corp_name}({c.stock_code}) — {c.report_nm[:30]}\n  점수: {c.ai_score}/25\n"
            await send_telegram(msg)

    async def _execute_entries(self) -> None:
        """DB에서 is_actionable=True & entered_at IS NULL인 공시를 읽어 진입"""
        if not self._order_manager:
            return

        # DB에서 미진입 매수 후보 조회
        candidates_result = await self._db.execute(
            select(Disclosure).where(
                Disclosure.is_actionable == True,  # noqa: E712
                Disclosure.entered_at.is_(None),
            ).order_by(Disclosure.ai_score.desc())
        )
        candidates = list(candidates_result.scalars().all())
        if not candidates:
            return

        current_holdings = await self._portfolio.get_holdings_count()
        max_holdings = self._cfg["max_holdings"]
        available_slots = max_holdings - current_holdings

        if available_slots <= 0:
            logger.info("스윙 보유 종목 수 제한 도달")
            return

        position_ratio = self._cfg["position_ratio"]
        gap_limit = self._cfg["gap_limit_pct"]

        for candidate in candidates[:available_slots]:
            existing = await self._portfolio.get_holding(candidate.stock_code)
            if existing:
                continue

            try:
                kis_stock = await self._get_kis_stock()
                price_data = await kis_stock.get_price(candidate.stock_code)
                current_price = price_data.current_price

                if current_price <= 0:
                    continue

                # 갭 필터: 전일 종가 대비 과도한 갭상승 시 추격 매수 금지
                prev_close = price_data.current_price - price_data.change_price
                if prev_close > 0:
                    gap_pct = (current_price - prev_close) / prev_close
                    if gap_pct >= gap_limit:
                        logger.info("갭 필터 차단", stock_code=candidate.stock_code, gap=f"{gap_pct:.1%}")
                        continue

                total_asset = await self._portfolio.get_total_asset()
                if total_asset <= 0:
                    total_asset = settings.mock_initial_capital
                max_amount = int(total_asset * position_ratio)
                quantity = max(1, max_amount // current_price)

                # 리스크 체크
                if self._risk_manager:
                    order_amount = current_price * quantity
                    is_ok, reason = self._risk_manager.check_can_trade(
                        candidate.stock_code, order_amount, total_asset, current_holdings,
                    )
                    if not is_ok:
                        logger.warning("스윙 리스크 거부", stock_code=candidate.stock_code, reason=reason)
                        continue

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
                    if self._risk_manager:
                        self._risk_manager.record_trade(
                            candidate.stock_code, current_price * quantity, total_asset=total_asset,
                        )
                    # 진입 완료 기록 (재시작 시 중복 진입 방지)
                    candidate.entered_at = datetime.now(timezone.utc)
                    await self._db.commit()
                    logger.info("스윙 매수 체결", stock_code=candidate.stock_code, name=candidate.corp_name, quantity=quantity, price=current_price)
                    current_holdings += 1
            except Exception as e:
                logger.error("스윙 매수 실패", stock_code=candidate.stock_code, error=str(e))

    async def _check_exits(self) -> None:
        if not self._order_manager:
            return

        result = await self._db.execute(select(Holding))
        holdings = list(result.scalars().all())

        stop_loss = self._cfg["stop_loss_pct"]
        take_profit = self._cfg["take_profit_pct"]
        max_hold_days = self._cfg["max_hold_days"]

        for h in holdings:
            buy_trade = (await self._db.execute(
                select(Trade).where(
                    and_(
                        Trade.stock_code == h.stock_code,
                        Trade.side == "buy",
                        Trade.status.in_(["filled", "simulated"]),
                    )
                ).order_by(Trade.created_at.desc()).limit(1)
            )).scalar_one_or_none()

            if not buy_trade:
                continue

            days_held = _business_days_between(buy_trade.created_at, datetime.now(timezone.utc))

            try:
                kis_stock = await self._get_kis_stock()
                price_data = await kis_stock.get_price(h.stock_code)
                current_price = price_data.current_price

                if current_price <= 0:
                    continue

                pnl_pct = (current_price - h.average_buy_price) / h.average_buy_price
                sell_reason = None

                if pnl_pct <= stop_loss:
                    sell_reason = f"손절 ({pnl_pct:.1%})"
                elif pnl_pct >= take_profit:
                    sell_reason = f"익절 ({pnl_pct:.1%})"
                elif days_held >= max_hold_days:
                    sell_reason = f"기간 만료 ({days_held}거래일)"

                if sell_reason:
                    trade = await self._order_manager.execute_sell(
                        h.stock_code, h.quantity, 0,
                        estimated_price=current_price,
                    )
                    if trade.status in ("filled", "simulated"):
                        await self._portfolio.update_after_sell(h.stock_code, h.quantity, current_price)
                        if self._risk_manager:
                            from app.worker.engine.executor.risk_manager import calculate_net_profit
                            profit = calculate_net_profit(float(h.average_buy_price), float(current_price), h.quantity)
                            total_asset = await self._portfolio.get_total_asset()
                            self._risk_manager.record_trade(h.stock_code, current_price * h.quantity, profit, total_asset)
                        logger.info("스윙 청산", stock_code=h.stock_code, reason=sell_reason, days=days_held, pnl=f"{pnl_pct:.1%}")
            except Exception as e:
                logger.error("스윙 청산 체크 실패", stock_code=h.stock_code, error=str(e))
