"""무상증자 드리프트(free_issue) 이벤트 전략 엔진.

무상증자결정 원공시 익일 시가 진입 → 5거래일 고정보유 → 만기일 종가(장마감 동시호가)
청산. 중간 익절·타이트 손절 없이 재난 손절(-10%)만 둔다. AI 게이트 미사용(ADR 0004).

하루 흐름 (KST, 영업일):
    07:50~08:30  DART 폴링 — 직전 영업일~어제 접수된 무상증자결정 원공시 수집·게이트·스테이징
    08:30~09:00  장전 동시호가 시장가 매수 (09:00 시가 체결 — 백테스트 진입가 재현)
    09:00~15:20  보유 감시 — 재난 손절 폴링(5분) + 철회 공시 폴링(30분)
    15:20~15:28  만기(D+hold_days) 보유 장마감 동시호가 매도 (종가 체결)

백테스트 근거: shadow_dart_drift.py 2년 이벤트 스터디 + 보유경로 분석
(docs/strategy-research.md 2026-07-21). in-sample — 판정 트리거 20건/6개월.
"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timedelta
from uuid import uuid4

import redis.asyncio as aioredis
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.logging.scan_detail_logger import record_entry_detail, record_scan_detail
from app.common.logging.scan_logger import record_scan
from app.common.market.calendar import is_kr_business_day, is_kr_holiday
from app.common.market.timezone import KST
from app.domains.disclosure.models import Disclosure
from app.external.dart.client import DartClient
from app.worker.trading.core.defaults import BUY_SUCCESS_STATUSES
from app.worker.trading.core.engine_base import EngineBase
from app.worker.trading.strategy.free_issue.classifier import (
    is_free_issue,
    is_free_issue_withdrawal,
)

logger = structlog.get_logger()

_DEFAULTS = {
    "hold_days": 5,  # 진입일 포함 보유 거래일 (만기 = 진입일 + hold_days-1 영업일 종가)
    "stop_loss_pct": -0.10,  # 재난 손절 — 타이트 SL 금지 (ADR 0004)
    "max_holdings": 2,
    "min_avg_trading_value": 1_000_000_000,  # 직전 20봉 평균 거래대금 하한
    "min_price": 1000,
    "dedup_days": 10,  # 같은 종목 무상증자 재공시 클러스터 억제
    "sl_poll_sec": 300,
    "withdrawal_poll_sec": 1800,
}


def _add_business_days(start: datetime, days: int) -> datetime:
    """영업일 기준 N일 뒤 (주말·공휴일 제외)."""
    current = start
    added = 0
    while added < days:
        current += timedelta(days=1)
        if current.weekday() >= 5 or is_kr_holiday(current.date()):
            continue
        added += 1
    return current


def _is_matured(due: datetime, now: datetime) -> bool:
    """만기 도달 여부 — 양쪽을 KST 날짜로 정규화해 비교.

    exit_due_at 은 진입 시각(08:30 KST)을 기준으로 기록되므로 UTC 로는 전일
    23:30 이다. UTC 날짜로 비교하면 만기가 하루 앞당겨져 4거래일만 보유한다.
    """
    return due.astimezone(KST).date() <= now.astimezone(KST).date()


def _prev_business_day(day: datetime) -> datetime:
    current = day
    while True:
        current -= timedelta(days=1)
        if current.weekday() < 5 and not is_kr_holiday(current.date()):
            return current


class FreeIssueEngine(EngineBase):
    """무상증자 드리프트 이벤트 전략 엔진 (스케줄·이벤트 전략)."""

    def __init__(
        self,
        db: AsyncSession,
        redis_client: aioredis.Redis,
        strategy_config: dict | None = None,
        order_gateway=None,
        capital_manager=None,
    ) -> None:
        super().__init__(
            db,
            redis_client,
            strategy_config,
            order_gateway=order_gateway,
            capital_manager=capital_manager,
            default_strategy_type="free_issue",
        )
        self._cfg = dict(_DEFAULTS)
        self._dart = DartClient()
        self._poll_done_today: str = ""
        self._non_business_day_logged: str = ""
        self._last_sl_check: float = 0.0
        self._last_withdrawal_check: float = 0.0

    async def _load_config(self) -> None:
        config = self._injected_config or {}
        for key in _DEFAULTS:
            val = config.get(key)
            if val is not None:
                self._cfg[key] = val
        # exit_rules.stop_loss 가 있으면 우선 (UI 편집 경로 호환)
        sl = (config.get("exit_rules") or {}).get("stop_loss") or {}
        if sl.get("is_enabled") and sl.get("pct") is not None:
            self._cfg["stop_loss_pct"] = sl["pct"]
        logger.info("무상증자 드리프트 설정 로드", config=self._cfg, strategy=self._strategy_type)

    async def start(self) -> None:
        self._is_running = True
        await self._init_kis()
        await self._load_config()
        logger.info("엔진 시작", strategy_type=self._strategy_type, label="무상증자드리프트")

        while self._is_running:
            try:
                now = datetime.now(KST)
                today = now.strftime("%Y-%m-%d")
                t = now.hour * 60 + now.minute

                if not is_kr_business_day(now):
                    if self._non_business_day_logged != today:
                        logger.info("비영업일 대기", date=today, strategy=self._strategy_type)
                        self._non_business_day_logged = today
                    await asyncio.sleep(600)
                    continue

                if 7 * 60 + 50 <= t < 8 * 60 + 30 and self._poll_done_today != today:
                    await self._poll_and_stage(now)
                    self._poll_done_today = today

                # 08:30~09:00 장전 동시호가 매수 — 매분 재시도(entered_at 마킹으로 idempotent)
                if 8 * 60 + 30 <= t < 9 * 60:
                    await self._auction_entry(now)

                # 09:00~15:20 보유 감시 (재난 손절 + 철회 공시)
                if 9 * 60 <= t < 15 * 60 + 20:
                    await self._watch_holdings(now)

                # 15:20~15:28 만기 보유 장마감 동시호가 매도 — 매분 재시도(sell_pending 가드)
                if 15 * 60 + 20 <= t < 15 * 60 + 28:
                    await self._maturity_exit(now)

                if t >= 15 * 60 + 30 or t < 7 * 60 + 50:
                    from app.common.market.hours import seconds_until_kst

                    wait = seconds_until_kst(7, 50)
                    logger.info("장외 대기", strategy_type=self._strategy_type, wait_minutes=round(wait / 60))
                    await asyncio.sleep(wait)
                    continue

                await asyncio.sleep(60)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("무상증자 엔진 오류", error=str(e), strategy=self._strategy_type)
                await asyncio.sleep(60)

    # ── 폴링·스테이징 ────────────────────────────────────────────

    async def _poll_and_stage(self, now: datetime) -> None:
        """직전 영업일~어제 접수된 무상증자결정 원공시를 수집해 오늘 진입 후보로 스테이징.

        백테스트 규칙 재현: rcept_dt 다음 첫 거래일(=오늘) 시가 진입. 주말·공휴일
        공시는 직전 영업일 범위로 함께 커버된다.
        """
        bgn = _prev_business_day(now).strftime("%Y%m%d")
        end = (now - timedelta(days=1)).strftime("%Y%m%d")
        if bgn > end:  # 직전 영업일이 곧 어제보다 미래일 수는 없으나 방어
            end = bgn
        filings = await self._dart.search_disclosures(bgn_de=bgn, end_de=end, pblntf_ty="B")

        matched = [
            f
            for f in filings
            if f.is_listed
            and f.corp_cls in ("Y", "K")
            and len((f.stock_code or "").strip()) == 6
            and is_free_issue(f.report_nm)
        ]
        scan_log = await record_scan(
            self._db,
            strategy_type=self._strategy_type,
            total_checked=len(filings),
            candidates_found=len(matched),
            trading_mode=self._trading_mode,
            strategy_config_id=(self._injected_config or {}).get("id"),
            message=f"무상증자결정 원공시 {len(matched)}건 (DART B {bgn}~{end})",
        )
        if not matched:
            return

        passed = 0
        kis_stock = await self._get_kis_stock()
        for f in matched:
            code = f.stock_code.strip()
            existing = (
                await self._db.execute(
                    select(Disclosure).where(
                        Disclosure.rcept_no == f.rcept_no,
                        Disclosure.trading_mode == self._trading_mode,
                    )
                )
            ).scalar_one_or_none()
            if existing:
                continue

            block_reason, metrics = await self._gate_block_reason(kis_stock, code, f.rcept_dt)
            row = Disclosure(
                rcept_no=f.rcept_no,
                stock_code=code,
                corp_name=f.corp_name,
                report_nm=f.report_nm.strip(),
                rcept_dt=f.rcept_dt,
                corp_cls=f.corp_cls,
                event_type="free_issue",
                # is_actionable 은 swing 계열 대표선정(GROUP_2) 스윕 대상 필드 —
                # free_issue 는 자체 파이프라인이므로 False 로 격리한다.
                is_actionable=False,
                exclude_reason=block_reason,
                trading_mode=self._trading_mode,
            )
            self._db.add(row)
            await self._db.commit()

            if scan_log is not None:
                await record_scan_detail(
                    self._db,
                    scan_log_id=scan_log.id,
                    stock_code=code,
                    stock_name=f.corp_name,
                    phase="entry_rejected" if block_reason else "candidate",
                    block_reason=block_reason,
                    detail=f.report_nm.strip()[:200],
                    trading_mode=self._trading_mode,
                    strategy_type=self._strategy_type,
                    pipeline_id=str(uuid4()),
                    price_at_event=metrics.get("last_close"),
                    context={"rcept_no": f.rcept_no, "rcept_dt": f.rcept_dt, **metrics},
                )
            if not block_reason:
                passed += 1
        if scan_log is not None:
            scan_log.filter_passed = passed
            await self._db.commit()
        logger.info(
            "무상증자 스테이징 완료",
            matched=len(matched),
            passed=passed,
            strategy=self._strategy_type,
        )

    async def _gate_block_reason(self, kis_stock, code: str, rcept_dt: str) -> tuple[str | None, dict[str, int]]:
        """진입 게이트 — (차단 사유, 지표 컨텍스트). 통과면 사유 None. 백테스트와 동일 기준."""
        recent = (
            await self._db.execute(
                select(Disclosure)
                .where(
                    Disclosure.stock_code == code,
                    Disclosure.event_type == "free_issue",
                    Disclosure.trading_mode == self._trading_mode,
                    Disclosure.exclude_reason.is_(None),
                )
                .order_by(Disclosure.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if recent:
            prev = datetime.strptime(recent.rcept_dt, "%Y%m%d")
            cur = datetime.strptime(rcept_dt, "%Y%m%d")
            if (cur - prev).days <= self._cfg["dedup_days"]:
                return f"dedup({self._cfg['dedup_days']}일 내 동일종목 무상증자)", {}

        try:
            end = (datetime.now(KST) - timedelta(days=1)).strftime("%Y%m%d")
            start = (datetime.now(KST) - timedelta(days=45)).strftime("%Y%m%d")
            bars = await kis_stock.get_daily_price_range(code, start_date=start, end_date=end, period="D")
            bars = sorted([b for b in bars if b.close_price > 0], key=lambda b: b.date)[-20:]
        except Exception as e:
            return f"일봉 조회 실패({e})", {}
        if not bars:
            return "일봉 없음", {}
        avg_tv = sum(b.close_price * b.volume for b in bars) / len(bars)
        metrics = {"avg_trading_value_20d": int(avg_tv), "last_close": bars[-1].close_price}
        if avg_tv < self._cfg["min_avg_trading_value"]:
            return f"유동성 미달(평균 거래대금 {int(avg_tv):,} < {self._cfg['min_avg_trading_value']:,})", metrics
        if bars[-1].close_price < self._cfg["min_price"]:
            return f"저가주({bars[-1].close_price} < {self._cfg['min_price']})", metrics
        return None, metrics

    # ── 진입 (장전 동시호가) ─────────────────────────────────────

    async def _auction_entry(self, now: datetime) -> None:
        bgn = _prev_business_day(now).strftime("%Y%m%d")
        staged = (
            (
                await self._db.execute(
                    select(Disclosure).where(
                        Disclosure.event_type == "free_issue",
                        Disclosure.trading_mode == self._trading_mode,
                        Disclosure.exclude_reason.is_(None),
                        Disclosure.entered_at.is_(None),
                        Disclosure.rcept_dt >= bgn,
                    )
                )
            )
            .scalars()
            .all()
        )
        if not staged:
            return

        max_holdings = self._cfg["max_holdings"]
        batch: dict[str, int] = {}
        if self._capital_manager:
            batch = await self._capital_manager.allocate_batch(
                self._strategy_type, [(d.stock_code, 1.0) for d in staged]
            )
        # 건당 캡 = 전략 풀 / max_holdings — 이벤트가 1건뿐인 날 풀 전체가
        # 한 종목에 쏠리는 것을 막는다(복권형 꼬리 분포 사이징 규율).
        total = sum(batch.values())
        per_cap = total // max_holdings if total else 0

        kis_stock = await self._get_kis_stock()
        for d in staged:
            if (await self._portfolio.get_holdings_count()) >= max_holdings:
                logger.info("최대 보유 도달 — 진입 보류", strategy=self._strategy_type)
                break
            if await self._portfolio.get_holding(d.stock_code):
                continue
            try:
                price_data = await kis_stock.get_price(d.stock_code)
                ref_price = price_data.current_price  # 장전 = 전일종가/예상체결가
                if ref_price <= 0:
                    continue
                allocated = min(batch.get(d.stock_code, 0), per_cap) if batch else 0
                quantity = allocated // ref_price
                if quantity <= 0:
                    logger.info(
                        "가용자금 부족",
                        stock_code=d.stock_code,
                        allocated=allocated,
                        strategy=self._strategy_type,
                    )
                    continue
                trade = await self._execute_buy(
                    d.stock_code,
                    quantity,
                    0,  # 시장가 — 장전 접수 시 09:00 시가 체결 (백테스트 진입가 재현)
                    estimated_price=ref_price,
                    trade_reason="무상증자드리프트",
                )
                if trade and getattr(trade, "status", None) in BUY_SUCCESS_STATUSES:
                    d.entered_at = datetime.now(KST)
                    d.entered_price = ref_price
                    d.exit_due_at = _add_business_days(now, self._cfg["hold_days"] - 1)
                    await self._db.commit()
                    await record_entry_detail(
                        self._db,
                        stock_code=d.stock_code,
                        stock_name=d.corp_name,
                        strategy_type=self._strategy_type,
                        phase="entry",
                        trading_mode=self._trading_mode,
                        detail=f"매수 체결 qty={quantity} 만기={d.exit_due_at.strftime('%Y-%m-%d')}",
                        price_at_event=ref_price,
                        context={"rcept_no": d.rcept_no, "rcept_dt": d.rcept_dt},
                    )
                    logger.info(
                        "무상증자 진입",
                        stock_code=d.stock_code,
                        quantity=quantity,
                        exit_due=d.exit_due_at.strftime("%Y-%m-%d"),
                        strategy=self._strategy_type,
                    )
            except Exception as e:
                logger.error("진입 실패", stock_code=d.stock_code, error=str(e), strategy=self._strategy_type)

    # ── 보유 감시 (재난 손절·철회) ───────────────────────────────

    async def _watch_holdings(self, now: datetime) -> None:
        holdings = await self._portfolio.get_holdings()
        if not holdings:
            return
        mono = time.monotonic()

        if mono - self._last_sl_check >= self._cfg["sl_poll_sec"]:
            self._last_sl_check = mono
            kis_stock = await self._get_kis_stock()
            for h in holdings:
                if self._is_sell_pending(h.stock_code):
                    continue
                try:
                    cur = (await kis_stock.get_price(h.stock_code)).current_price
                    if cur <= 0 or h.average_buy_price <= 0:
                        continue
                    pnl = cur / h.average_buy_price - 1
                    if pnl <= self._cfg["stop_loss_pct"]:
                        await self._execute_sell(
                            h.stock_code,
                            h.quantity,
                            0,  # 시장가 — 재난 손절은 체결 우선
                            estimated_price=cur,
                            trade_reason=f"재난손절 {pnl * 100:.1f}%",
                        )
                        self._mark_sell_pending(h.stock_code)
                        logger.info(
                            "재난 손절",
                            stock_code=h.stock_code,
                            pnl_pct=round(pnl * 100, 2),
                            strategy=self._strategy_type,
                        )
                except Exception as e:
                    logger.error("손절 체크 실패", stock_code=h.stock_code, error=str(e), strategy=self._strategy_type)

        if mono - self._last_withdrawal_check >= self._cfg["withdrawal_poll_sec"]:
            self._last_withdrawal_check = mono
            try:
                today_filings = await self._dart.search_disclosures(bgn_de=now.strftime("%Y%m%d"), pblntf_ty="B")
                held_codes = {h.stock_code for h in holdings}
                for f in today_filings:
                    code = (f.stock_code or "").strip()
                    if code in held_codes and is_free_issue_withdrawal(f.report_nm):
                        h = next(x for x in holdings if x.stock_code == code)
                        if self._is_sell_pending(code):
                            continue
                        await self._execute_sell(code, h.quantity, 0, trade_reason="무상증자 철회 청산")
                        self._mark_sell_pending(code)
                        logger.info("철회 공시 감지 — 즉시 청산", stock_code=code, strategy=self._strategy_type)
            except Exception as e:
                logger.error("철회 폴링 실패", error=str(e), strategy=self._strategy_type)

    # ── 만기 청산 (장마감 동시호가) ──────────────────────────────

    async def _maturity_exit(self, now: datetime) -> None:
        holdings = await self._portfolio.get_holdings()
        for h in holdings:
            if self._is_sell_pending(h.stock_code):
                continue
            due = await self._exit_due_for(h)
            if due is None or not _is_matured(due, now):
                continue
            try:
                await self._execute_sell(
                    h.stock_code,
                    h.quantity,
                    0,  # 시장가 — 15:20~ 접수 시 장마감 동시호가(종가) 체결
                    trade_reason=f"만기청산 D+{self._cfg['hold_days']}",
                )
                self._mark_sell_pending(h.stock_code)
                logger.info("만기 청산", stock_code=h.stock_code, strategy=self._strategy_type)
            except Exception as e:
                logger.error("만기 청산 실패", stock_code=h.stock_code, error=str(e), strategy=self._strategy_type)

    async def _exit_due_for(self, holding) -> datetime | None:
        """만기일 — 진입 시 disclosure.exit_due_at 기록 우선, 없으면 holding 생성일 폴백."""
        row = (
            await self._db.execute(
                select(Disclosure)
                .where(
                    Disclosure.stock_code == holding.stock_code,
                    Disclosure.event_type == "free_issue",
                    Disclosure.trading_mode == self._trading_mode,
                    Disclosure.entered_at.is_not(None),
                )
                .order_by(Disclosure.entered_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if row and row.exit_due_at:
            return row.exit_due_at
        created = getattr(holding, "created_at", None)
        if created is None:
            return None
        return _add_business_days(created.astimezone(KST), self._cfg["hold_days"] - 1)
