"""종가베팅 엔진 — 단테 Core 전략

15:20~15:30 종가 매수, 다음 날 오전 매도
"""

import asyncio
import time
from datetime import datetime

import redis.asyncio as aioredis
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.market.calendar import is_kr_business_day
from app.common.market.timezone import KST
from app.common.notification.telegram import send_telegram
from app.common.stock.resolver import ensure_stock_registered, resolve_stock_name
from app.domains.disclosure.models import Disclosure
from app.domains.disclosure.score_utils import clamp_score_100
from app.domains.setting.repositories import SettingRepository
from app.external.kis.auth import KisAuth, get_trading_mode
from app.external.kis.domestic_stock import KisDomesticStock
from app.external.kis.rest_client import KisRestClient
from app.worker.trading.defaults import DEFAULT_INITIAL_CAPITAL, KIS_SELL_PENDING_TIMEOUT_SEC
from app.worker.trading.executor.order_manager import OrderManager
from app.worker.trading.executor.portfolio import PortfolioManager
from app.worker.trading.executor.risk_manager import RiskManager, calculate_net_profit
from app.worker.trading.exit import resolve_exit_config
from app.worker.trading.strategy.closing_price.breakout_scanner import BreakoutScanner
from app.worker.trading.strategy.closing_price.scanner import ClosingPriceScanner

logger = structlog.get_logger()

_DEFAULTS = {
    "stop_loss_pct": -0.05,
    "take_profit_pct": 0.05,
    "morning_exit_hour": 10,
    "morning_exit_minute": 0,
    "max_holdings": 5,
}


class ClosingPriceEngine:
    """종가베팅 엔진 (단테 Core)"""

    def __init__(
        self,
        db: AsyncSession,
        redis_client: aioredis.Redis,
        strategy_config: dict | None = None,
        order_gateway=None,
        capital_manager=None,
    ) -> None:
        self._capital_manager = capital_manager
        self._db = db
        self._redis = redis_client
        self._is_running = False
        self._injected_config = strategy_config
        self._order_gateway = order_gateway
        self._strategy_type = (strategy_config or {}).get("strategy_type", "closing_price")

        self._portfolio = PortfolioManager(db, strategy_type=self._strategy_type)
        self._order_manager: OrderManager | None = None
        self._risk_manager: RiskManager | None = None

        self._cfg = dict(_DEFAULTS)
        self._sell_pending: dict[str, float] = {}  # 매도 KIS 확인 대기: stock_code → monotonic ts
        self._scan_done_today: str = ""
        self._entry_done_today: str = ""
        self._exit_done_today: str = ""
        self._non_business_day_logged: str = ""
        self._candidates: list = []

        # position_sizing 기본값 (_load_config에서 덮어씀)
        self._ps_min_ratio: float = 0.20
        self._ps_base_ratio: float = 0.30
        self._ps_max_ratio: float = 0.45
        self._ps_tier_max_threshold: int = 80
        self._ps_tier_base_threshold: int = 50

    async def _load_config(self) -> None:
        repo = SettingRepository(self._db)
        config = self._injected_config
        if not config:
            cfg_obj = await repo.find_active_strategy_config("strategy")
            config = cfg_obj.config if cfg_obj else None

        if config:
            for key in _DEFAULTS:
                val = config.get(key)
                if val is not None:
                    self._cfg[key] = val
            # exit_rules 구조 파싱 → self._cfg 에 반영
            ec = resolve_exit_config(config, strategy_type=self._strategy_type)
            self._cfg["stop_loss_pct"] = ec.stop_loss.pct
            self._cfg["take_profit_pct"] = ec.take_profit.pct
            if ec.force_exit.is_enabled:
                self._cfg["morning_exit_hour"] = ec.force_exit.hour
                self._cfg["morning_exit_minute"] = ec.force_exit.minute

        risk_config = config.get("risk", {}) if config else {}
        self._risk_manager = RiskManager(risk_config)

        # position_sizing 설정 로드 (없으면 기본값 유지)
        ps = (config or {}).get("position_sizing", {})
        if ps:
            self._ps_min_ratio = ps.get("min_ratio", self._ps_min_ratio)
            self._ps_base_ratio = ps.get("base_ratio", self._ps_base_ratio)
            self._ps_max_ratio = ps.get("max_ratio", self._ps_max_ratio)
            self._ps_tier_max_threshold = ps.get("tier_max_threshold", self._ps_tier_max_threshold)
            self._ps_tier_base_threshold = ps.get("tier_base_threshold", self._ps_tier_base_threshold)
        logger.info("종가베팅 설정 로드", config=self._cfg, strategy=self._strategy_type)

    async def _init_kis(self) -> None:
        mode = await get_trading_mode(self._redis)
        self._trading_mode = mode
        self._portfolio._trading_mode = mode
        auth = KisAuth(redis_client=self._redis, mode=mode)
        kis_stock = KisDomesticStock(KisRestClient(auth))
        if not self._order_gateway:
            self._order_manager = OrderManager(
                kis_stock,
                self._db,
                strategy_type=self._strategy_type,
                trading_mode=mode,
            )

    async def _get_kis_stock(self) -> KisDomesticStock:
        auth = KisAuth(redis_client=self._redis, mode=self._trading_mode)
        return KisDomesticStock(KisRestClient(auth))

    async def _execute_buy(self, stock_code, quantity, price, **kwargs):
        if self._order_gateway:
            return await self._order_gateway.execute_buy(self._strategy_type, stock_code, quantity, price, **kwargs)
        return await self._order_manager.execute_buy(stock_code, quantity, price, **kwargs)

    async def _execute_sell(self, stock_code, quantity, price, **kwargs):
        if self._order_gateway:
            return await self._order_gateway.execute_sell(self._strategy_type, stock_code, quantity, price, **kwargs)
        return await self._order_manager.execute_sell(stock_code, quantity, price, **kwargs)

    def _is_sell_pending(self, stock_code: str) -> bool:
        ts = self._sell_pending.get(stock_code)
        if ts is None:
            return False
        if time.monotonic() - ts > KIS_SELL_PENDING_TIMEOUT_SEC:
            self._sell_pending.pop(stock_code, None)
            return False
        return True

    def _mark_sell_pending(self, stock_code: str) -> None:
        self._sell_pending[stock_code] = time.monotonic()

    async def start(self) -> None:
        self._is_running = True
        await self._init_kis()
        await self._load_config()
        # 글로벌 잔고 동기화는 MultiStrategyEngine에서 이미 완료

        _label = "종가돌파추격" if self._strategy_type == "breakout" else "Dante(Core)"
        logger.info("엔진 시작", strategy_type=self._strategy_type, label=_label)

        while self._is_running:
            try:
                now = datetime.now(KST)
                today = now.strftime("%Y-%m-%d")
                hour, minute = now.hour, now.minute

                if not is_kr_business_day(now):
                    if self._non_business_day_logged != today:
                        logger.info("비영업일로 종가 전략 엔진 대기", strategy_type=self._strategy_type, date=today)
                        self._non_business_day_logged = today
                    await asyncio.sleep(300)
                    continue

                # 15:10~15:18 — 종가형 조건을 더 정확히 보기 위해 장 후반에 스캔
                if (hour == 15 and 10 <= minute < 19) and self._scan_done_today != today:
                    await self._scan_candidates()
                    self._scan_done_today = today
                    continue

                # 15:20~15:30 — 종가 매수
                if hour == 15 and 20 <= minute < 30 and self._entry_done_today != today:
                    await self._closing_price_entry()
                    self._entry_done_today = today
                    continue

                # 09:00~10:00 — 다음 날 오전 매도
                if 9 <= hour < self._cfg["morning_exit_hour"] or (
                    hour == self._cfg["morning_exit_hour"] and minute <= self._cfg["morning_exit_minute"]
                ):
                    if self._exit_done_today != today:
                        await self._morning_exit()
                        # 10:00까지 반복 체크 (09:00에 한번, 이후 1분마다)
                        if hour == self._cfg["morning_exit_hour"] and minute >= self._cfg["morning_exit_minute"]:
                            self._exit_done_today = today

                # 활성 시간대 외 → 다음 활성 시간까지 sleep
                # 활성: 09:00~10:30 (매도), 15:10~15:30 (스캔/매수)
                t = hour * 60 + minute
                if t > 10 * 60 + 30 and t < 15 * 60 + 10:
                    # 10:30~15:10 사이: 15:10까지 sleep
                    from app.common.market.hours import seconds_until_kst

                    wait = seconds_until_kst(15, 10)
                    logger.info(
                        "활성 시간 대기",
                        strategy_type=self._strategy_type,
                        next_active="15:10",
                        wait_minutes=round(wait / 60),
                    )
                    await asyncio.sleep(wait)
                    continue
                if t >= 15 * 60 + 30:
                    # 15:30 이후: 다음날 09:00까지 sleep
                    from app.common.market.hours import seconds_until_kst

                    wait = seconds_until_kst(9, 0)
                    logger.info(
                        "장외 시간, 다음 장까지 대기", strategy_type=self._strategy_type, wait_minutes=round(wait / 60)
                    )
                    await asyncio.sleep(wait)
                    continue
                if t < 9 * 60:
                    # 09:00 이전: 09:00까지 sleep
                    from app.common.market.hours import seconds_until_kst

                    wait = seconds_until_kst(9, 0)
                    logger.info("장 시작 대기", strategy_type=self._strategy_type, wait_minutes=round(wait / 60))
                    await asyncio.sleep(wait)
                    continue

                await asyncio.sleep(60)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("종가베팅 엔진 오류", error=str(e), strategy=self._strategy_type)
                await asyncio.sleep(60)

    async def stop(self) -> None:
        self._is_running = False

    # ── 스캔 ─────────────────────────────────────────────

    async def _scan_candidates(self) -> None:
        """14:30 종목 스캔 — AI 필터 포함"""
        from app.common.logging.scan_logger import record_scan

        label = "종가돌파추격" if self._strategy_type == "breakout" else "Dante(Core)"
        strategy_config_id = await SettingRepository(self._db).find_config_id_by_strategy_type(self._strategy_type)

        logger.info(f"{label} 스캔 시작", strategy=self._strategy_type)
        kis_stock = await self._get_kis_stock()
        scanner_cfg = (self._injected_config or {}).get("scanner", {})
        if self._strategy_type == "breakout":
            scanner = BreakoutScanner(scanner_cfg)
        else:
            scanner = ClosingPriceScanner(scanner_cfg)
        raw_candidates = await scanner.scan(kis_stock)

        if not raw_candidates:
            logger.info(f"{label}: 조건 충족 종목 없음", strategy=self._strategy_type)
            self._candidates = []
            await record_scan(
                self._db,
                self._strategy_type,
                total_checked=50,
                status="no_data",
                message=f"{label}: 조건 충족 종목 없음",
                strategy_config_id=strategy_config_id,
                trading_mode=self._trading_mode,
            )
            return

        # AI 필터 — 병렬 처리
        from app.common.logging.ai_decision_logger import save_ai_decision
        from app.worker.trading.ai_advisor.config import create_ai_advisor

        sem = asyncio.Semaphore(5)
        targets = raw_candidates[:10]

        async def _assess(c):
            async with sem:
                advisor = create_ai_advisor(strategy_type=self._strategy_type)
                return await advisor.safe_assess_closing_price(c.stock_code, c.stock_name, c.detail)

        assessments = await asyncio.gather(*[_assess(c) for c in targets], return_exceptions=True)

        filtered = []
        for c, result in zip(targets, assessments):
            if isinstance(result, BaseException):
                logger.warning(
                    "종가베팅 AI 평가 실패",
                    stock_code=c.stock_code,
                    error=str(result),
                    strategy=self._strategy_type,
                )
                filtered.append(c)  # AI 실패 시 기술적 시그널 우선
                continue
            assessment = result
            decision = "hold" if assessment.verdict == "skip" else "buy"
            await save_ai_decision(
                self._db,
                stock_code=c.stock_code,
                decision=decision,
                confidence=assessment.confidence,
                reasoning=assessment.reason,
                strategy_type=self._strategy_type,
                trading_mode=self._trading_mode,
                indicators={"scan_detail": c.detail},
                provider="gemini",
                model="gemini-2.5-flash",
            )
            if assessment.verdict == "skip":
                logger.info(
                    "종가베팅 AI 차단",
                    stock_code=c.stock_code,
                    reason=assessment.reason,
                    strategy=self._strategy_type,
                )
                continue
            c.score += assessment.confidence * 10
            c.detail += f" | AI={assessment.verdict}({assessment.reason[:40]})"
            filtered.append(c)

        self._candidates = filtered[: self._cfg["max_holdings"]]

        # Disclosure에 후보 저장 (strategy_config_id는 _scan_candidates 시작 시 조회됨)

        today_str = datetime.now(KST).strftime("%Y%m%d")
        tag = "[돌파추격]" if self._strategy_type == "breakout" else "[종가베팅]"
        prefix = "breakout" if self._strategy_type == "breakout" else "closing"
        for c in self._candidates:
            normalized_score = int(clamp_score_100(c.score) or 0)
            await ensure_stock_registered(self._db, c.stock_code, c.stock_name)
            self._db.add(
                Disclosure(
                    strategy_config_id=strategy_config_id,
                    stock_code=c.stock_code,
                    corp_name=c.stock_name,
                    corp_cls="Y",
                    report_nm=f"{tag} {c.detail[:60]}",
                    rcept_no=f"{prefix}_{c.stock_code}_{today_str}",
                    rcept_dt=today_str,
                    ai_score=normalized_score,
                    ai_sentiment="positive",
                    ai_reasoning=c.detail[:500],
                    event_type="other",
                    entry_score=normalized_score,
                    scan_price=c.current_price,
                    is_actionable=True,
                    trading_mode=self._trading_mode,
                )
            )
        await self._db.commit()

        if self._candidates:
            emoji = "🚀" if self._strategy_type == "breakout" else "🌅"
            msg = f"{emoji} {label} 매수 후보 {len(self._candidates)}건\n\n"
            for c in self._candidates:
                msg += f"• {c.stock_name}({c.stock_code}) 점수={c.score:.0f}\n  {c.detail[:60]}\n"
            await send_telegram(msg)

        logger.info(f"{label} 스캔 완료", candidates=len(self._candidates), strategy=self._strategy_type)
        from app.common.logging.scan_logger import record_scan

        scan_log = await record_scan(
            self._db,
            self._strategy_type,
            total_checked=len(raw_candidates) + 50,  # scanner에서 필터 전 대략 50
            candidates_found=len(raw_candidates),
            candidates_passed=len(self._candidates),
            message=(
                f"{label}: {len(raw_candidates) + 50}건 스캔 → "
                f"{len(raw_candidates)}건 필터 통과 → {len(self._candidates)}건 매수 후보"
            ),
            strategy_config_id=strategy_config_id,
            trading_mode=self._trading_mode,
        )

        from uuid import uuid4

        from app.common.logging.scan_detail_logger import record_scan_detail

        for c in raw_candidates:
            is_passed = c in self._candidates
            await record_scan_detail(
                self._db,
                scan_log_id=scan_log.id,
                stock_code=c.stock_code,
                stock_name=c.stock_name,
                phase="ai_pass" if is_passed else "ai_block",
                score=c.score,
                detail=c.detail[:200],
                trading_mode=self._trading_mode,
                pipeline_id=str(uuid4()),
            )
        await self._db.commit()

    # ── 매수 ─────────────────────────────────────────────

    async def _closing_price_entry(self) -> None:
        """15:20~15:30 종가 매수"""
        # 항상 DB에서 대표 후보만 재조회 (대표 선정 배치 이후 상태 반영)
        self._candidates = await self._restore_candidates_from_db()

        if not self._candidates:
            logger.info("종가베팅: 매수 후보 없음", strategy=self._strategy_type)
            return

        current_holdings = await self._portfolio.get_holdings_count()
        max_holdings = self._cfg["max_holdings"]
        kis_stock = await self._get_kis_stock()

        for c in self._candidates:
            if current_holdings >= max_holdings:
                break

            existing = await self._portfolio.get_holding(c.stock_code)
            if existing:
                continue

            try:
                price_data = await kis_stock.get_price(c.stock_code)
                current_price = price_data.current_price
                if current_price <= 0:
                    continue

                # entry_score 기반 3-tier 포지션 사이징
                score = c.score or 0
                if score >= self._ps_tier_max_threshold:
                    position_ratio = self._ps_max_ratio
                    ps_tier = "large"
                elif score >= self._ps_tier_base_threshold:
                    position_ratio = self._ps_base_ratio
                    ps_tier = "base"
                else:
                    position_ratio = self._ps_min_ratio
                    ps_tier = "small"
                logger.info(
                    "포지션 사이징",
                    tier=ps_tier,
                    ratio=position_ratio,
                    score=score,
                    stock_code=c.stock_code,
                    strategy=self._strategy_type,
                )

                if self._capital_manager:
                    quantity = self._capital_manager.calculate_quantity(
                        self._strategy_type,
                        current_price,
                        position_ratio,
                    )
                    if quantity == 0:
                        logger.info("가용자금 부족", stock_code=c.stock_code, strategy=self._strategy_type)
                        continue
                    total_asset = await self._portfolio.get_total_asset()
                else:
                    total_asset = await self._portfolio.get_total_asset()
                    if total_asset <= 0:
                        total_asset = DEFAULT_INITIAL_CAPITAL
                    max_amount = int(total_asset * position_ratio)
                    quantity = max(1, max_amount // current_price)

                if self._capital_manager:
                    risk_total_asset = self._capital_manager.get_allocated_capital(self._strategy_type)
                else:
                    risk_total_asset = total_asset

                if self._risk_manager:
                    is_ok, reason = self._risk_manager.check_can_trade(
                        c.stock_code,
                        current_price * quantity,
                        risk_total_asset,
                        current_holdings,
                    )
                    if not is_ok:
                        logger.warning(
                            "종가베팅 리스크 거부",
                            stock_code=c.stock_code,
                            reason=reason,
                            strategy=self._strategy_type,
                        )
                        continue

                stock_name = await resolve_stock_name(self._db, c.stock_code, kis_stock)
                label = "종가돌파" if self._strategy_type == "breakout" else "종가베팅"
                buy_reason = f"{label} (score:{c.score:.0f})"[:64]
                trade = await self._execute_buy(
                    c.stock_code,
                    quantity,
                    current_price,
                    estimated_price=current_price,
                    stock_name=stock_name,
                    trade_reason=buy_reason,
                )
                if trade.status in ("filled", "simulated"):
                    await self._portfolio.update_after_buy(
                        c.stock_code,
                        stock_name,
                        trade.quantity,
                        trade.price,
                    )
                    if self._capital_manager:
                        self._capital_manager.reserve(self._strategy_type, trade.price * trade.quantity)
                    if self._risk_manager:
                        self._risk_manager.record_trade(
                            c.stock_code,
                            trade.total_amount,
                            total_asset=risk_total_asset,
                        )
                    current_holdings += 1
                    logger.info(
                        "종가베팅 매수",
                        stock_code=c.stock_code,
                        stock_name=stock_name,
                        price=current_price,
                        quantity=quantity,
                        strategy=self._strategy_type,
                    )
            except Exception as e:
                logger.error(
                    "종가베팅 매수 실패",
                    stock_code=c.stock_code,
                    error=str(e),
                    strategy=self._strategy_type,
                )

    # ── 매도 ─────────────────────────────────────────────

    async def _morning_exit(self) -> None:
        """다음 날 오전 매도 — 손절/익절/시간 만료"""
        holdings = await self._portfolio.get_holdings()
        if not holdings:
            return

        kis_stock = await self._get_kis_stock()
        now = datetime.now(KST)
        exit_hour = self._cfg["morning_exit_hour"]
        exit_min = self._cfg["morning_exit_minute"]
        force_exit = now.hour > exit_hour or (now.hour == exit_hour and now.minute >= exit_min)

        for h in holdings:
            if self._is_sell_pending(h.stock_code):
                continue
            try:
                price_data = await kis_stock.get_price(h.stock_code)
                current_price = price_data.current_price
                if current_price <= 0:
                    continue

                buy_price = float(h.average_buy_price)
                pnl_pct = (current_price - buy_price) / buy_price

                reason = None
                if pnl_pct <= self._cfg["stop_loss_pct"]:
                    reason = f"손절 {pnl_pct:.1%}"
                elif pnl_pct >= self._cfg["take_profit_pct"]:
                    reason = f"익절 {pnl_pct:.1%}"
                elif force_exit:
                    reason = f"시간만료 {exit_hour}:{exit_min:02d} pnl={pnl_pct:.1%}"

                if reason:
                    stock_name = await resolve_stock_name(self._db, h.stock_code, kis_stock)
                    logger.info(
                        "종가베팅 매도",
                        stock_code=h.stock_code,
                        reason=reason,
                        strategy=self._strategy_type,
                    )
                    trade = await self._execute_sell(
                        h.stock_code,
                        h.quantity,
                        current_price,
                        stock_name=stock_name,
                        trade_reason=reason[:64],
                    )
                    if trade.status in ("filled", "simulated"):
                        self._mark_sell_pending(h.stock_code)
                        if self._capital_manager:
                            self._capital_manager.release(self._strategy_type, trade.price * trade.quantity)
                        profit = calculate_net_profit(buy_price, float(trade.price), trade.quantity)
                        total_asset = await self._portfolio.get_total_asset()
                        if self._risk_manager:
                            self._risk_manager.record_trade(
                                h.stock_code,
                                trade.total_amount,
                                profit,
                                total_asset,
                            )
            except Exception as e:
                logger.error(
                    "종가베팅 매도 실패",
                    stock_code=h.stock_code,
                    error=str(e),
                    strategy=self._strategy_type,
                )

    async def _restore_candidates_from_db(self) -> list:
        """재기동 시 DB(Disclosure)에서 당일 미진입 후보를 복구"""
        from dataclasses import dataclass

        today_str = datetime.now(KST).strftime("%Y%m%d")
        prefix = "breakout" if self._strategy_type == "breakout" else "closing"

        result = await self._db.execute(
            select(Disclosure)
            .where(
                Disclosure.rcept_no.like(f"{prefix}_%_{today_str}"),
                Disclosure.is_actionable == True,  # noqa: E712
                Disclosure.is_representative == True,  # noqa: E712
                Disclosure.entered_at.is_(None),
                Disclosure.trading_mode == self._trading_mode,
            )
            .order_by(Disclosure.entry_score.desc())
        )
        rows = result.scalars().all()
        if not rows:
            return []

        @dataclass
        class RestoredCandidate:
            stock_code: str
            stock_name: str
            score: float
            detail: str

        candidates = [
            RestoredCandidate(
                stock_code=r.stock_code,
                stock_name=r.corp_name,
                score=r.entry_score or 0,
                detail=r.ai_reasoning or "",
            )
            for r in rows
        ]
        label = "종가돌파추격" if self._strategy_type == "breakout" else "Dante(Core)"
        logger.info(f"{label} DB에서 당일 후보 복구", count=len(candidates), strategy=self._strategy_type)
        return candidates
