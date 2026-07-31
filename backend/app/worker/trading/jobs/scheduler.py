"""주기적 배치 task 모음 — KIS 동기화, 가격 백필, 체결 보정, 대표 선정.

multi_engine.py에서 분리. 각 함수는 asyncio task로 create_task 되어 실행된다.
"""

from __future__ import annotations

import asyncio

import structlog

from app.external.kis.auth import get_trading_mode
from app.external.kis.domestic_stock import KisDomesticStock
from app.worker.trading.executor.entry_selector import (
    GROUP_1,
    GROUP_2,
    EntryRepresentativeSelector,
)
from app.worker.trading.executor.holding_sync import HoldingSync

logger = structlog.get_logger()

# 유니버스 스냅샷 라벨링 — 15:30 마감 직후는 KIS 분봉이 아직 정리 중일 수 있어 15:45 부터.
LABEL_START_MIN = 15 * 60 + 45
# 당일뿐 아니라 최근 며칠을 되짚는다(실행 창 45분 + 멱등). KIS 과거일 분봉은 수십 일 서빙된다.
LABEL_LOOKBACK_DAYS = 5


def is_engine_active_hours() -> bool:
    """엔진 인프라(KIS 동기화, 백필)가 활성화되어야 하는 시간인지 확인.

    한국 영업일(주말·공휴일 제외)의 PRE_MARKET(08:30) ~ MARKET_CLOSE+60분(16:30) 범위.
    """
    from app.common.market.calendar import is_kr_business_day
    from app.common.market.timezone import now_kst as _now_kst
    from app.external.kis.constants import (
        MARKET_CLOSE_HOUR,
        MARKET_CLOSE_MINUTE,
        PRE_MARKET_HOUR,
        PRE_MARKET_MINUTE,
    )

    now = _now_kst()
    if not is_kr_business_day(now):
        return False
    t = now.hour * 60 + now.minute
    start = PRE_MARKET_HOUR * 60 + PRE_MARKET_MINUTE  # 08:30
    end = MARKET_CLOSE_HOUR * 60 + MARKET_CLOSE_MINUTE + 60  # 16:30
    return start <= t <= end


def seconds_until_engine_active() -> int:
    """다음 엔진 활성 시간까지 남은 초를 계산한다.

    오늘이 영업일이고 아직 PRE_MARKET 전이면 오늘 PRE_MARKET 까지,
    그 외(장 마감 후 / 주말 / 공휴일)에는 다음 영업일 PRE_MARKET 까지.
    """
    from datetime import timedelta

    from app.common.market.calendar import is_kr_business_day
    from app.common.market.timezone import now_kst as _now_kst
    from app.external.kis.constants import PRE_MARKET_HOUR, PRE_MARKET_MINUTE

    now = _now_kst()
    target = now.replace(hour=PRE_MARKET_HOUR, minute=PRE_MARKET_MINUTE, second=0, microsecond=0)
    if now >= target or not is_kr_business_day(now):
        target += timedelta(days=1)
    # 주말·공휴일 스킵
    while not is_kr_business_day(target):
        target += timedelta(days=1)
    delta = int((target - now).total_seconds())
    return max(60, min(delta, 86400))


async def periodic_kis_sync(
    holding_sync: HoldingSync,
    kis_stock: KisDomesticStock,
    is_mock: bool = False,
) -> None:
    """장중 주기적으로 KIS 잔고와 DB Holding을 동기화."""
    from app.worker.trading.core.defaults import KIS_SYNC_INTERVAL_SEC

    while True:
        if not is_engine_active_hours():
            wait_sec = seconds_until_engine_active()
            logger.info("KIS 동기화: 장외 시간, 대기", wait_minutes=round(wait_sec / 60))
            await asyncio.sleep(wait_sec)
            continue
        await asyncio.sleep(KIS_SYNC_INTERVAL_SEC)
        try:
            changed = await holding_sync.sync_with_kis(kis_stock, is_mock=is_mock)
            if changed:
                logger.info("KIS 주기 동기화 완료", changed=changed)
        except asyncio.CancelledError:
            return
        except Exception as e:
            logger.debug("KIS 주기 동기화 실패", error=f"{type(e).__name__}: {e}")


async def periodic_holdings_subscribe(db, redis_client) -> None:
    """장중 30초마다 현재 보유종목을 collector 구독에 publish.

    daytrading 만 SUBSCRIBE_REQUEST_CHANNEL 을 사용하던 구조 때문에
    closing_price/swing/pullback/breakout 등 다른 전략의 보유종목은 KIS WebSocket 에
    구독되지 않아 프론트에 실시간 가격이 흐르지 않았다. holdings 를 external 구독으로
    강제해 30초 주기 REST 폴링이 아니라 tick 단위로 보유종목 평가금액이 갱신되도록 한다.
    """
    import json

    from sqlalchemy import select

    from app.domains.portfolio.models import Holding
    from app.worker.trading.core.defaults import SUBSCRIBE_REQUEST_CHANNEL

    while True:
        if not is_engine_active_hours():
            wait_sec = seconds_until_engine_active()
            await asyncio.sleep(wait_sec)
            continue
        await asyncio.sleep(30)
        try:
            stmt = select(Holding.stock_code).where(Holding.quantity > 0)
            result = await db.execute(stmt)
            codes = sorted({row[0] for row in result.all()})
            # SELECT 만 한 세션도 autobegin 트랜잭션이 떠 있으므로 commit 으로 종료
            # (trading-engine read-only 세션 누수 메모 참조).
            await db.commit()
            if not codes:
                continue
            await redis_client.publish(
                SUBSCRIBE_REQUEST_CHANNEL,
                json.dumps({"codes": codes, "source": "holdings", "force": False}),
            )
        except asyncio.CancelledError:
            return
        except Exception as e:
            logger.debug("holdings 구독 publish 실패", error=f"{type(e).__name__}: {e}")
            try:
                await db.rollback()
            except Exception:
                pass


async def periodic_price_backfill(db) -> None:
    """5분마다 scan_detail의 price_after_5m/10m을 백필."""
    from app.worker.trading.jobs.price_backfill import backfill_prices

    while True:
        if not is_engine_active_hours():
            wait_sec = seconds_until_engine_active()
            await asyncio.sleep(wait_sec)
            continue
        await asyncio.sleep(300)  # 5분
        try:
            updated = await backfill_prices(db, batch_size=50)
            if updated:
                logger.info("가격 백필 완료", updated=updated)
        except asyncio.CancelledError:
            return
        except Exception as e:
            logger.debug("가격 백필 실패", error=f"{type(e).__name__}: {e}")


async def daily_universe_labeling(db, kis_stock: KisDomesticStock) -> None:
    """장 마감 후 하루 1회, daytrading 유니버스 스냅샷에 당일 실현 라벨을 붙인다.

    Stage 0 계측의 후반부 — 스냅샷(스캐너)이 X, 이 잡이 y 를 만든다. 15:30 마감 직후는
    KIS 분봉이 아직 정리 중일 수 있어 15:45 이후부터 시도하고, 실패하면 엔진 활성
    시간(~16:30) 안에서 5분 주기로 재시도한다.

    당일뿐 아니라 **최근 며칠을 함께 훑는다**. 실행 창이 45분(15:45~16:30)뿐이라
    그 사이 배포·재시작이 겹치면 그날 라벨이 영구 누락되는데, 라벨링이 멱등이라
    이미 채워진 날은 SELECT 한 번으로 끝나기 때문에 되짚는 비용이 사실상 없다.
    """
    from datetime import timedelta

    from app.common.market.timezone import now_kst as _now_kst
    from app.worker.trading.jobs.universe_labeler import label_universe_snapshots

    last_run_date = ""

    while True:
        if not is_engine_active_hours():
            await asyncio.sleep(seconds_until_engine_active())
            continue
        await asyncio.sleep(300)
        now = _now_kst()
        today = now.strftime("%Y-%m-%d")
        if today == last_run_date or now.hour * 60 + now.minute < LABEL_START_MIN:
            continue
        try:
            labeled = 0
            for back in range(LABEL_LOOKBACK_DAYS):
                labeled += await label_universe_snapshots(
                    db, kis_stock, target_date=(now - timedelta(days=back)).date()
                )
            last_run_date = today
            logger.info("유니버스 스냅샷 라벨링 완료", date=today, labeled=labeled)
        except asyncio.CancelledError:
            return
        except Exception as e:
            # rollback 없이 넘어가면 세션이 abort 상태로 굳어 이후 재시도가 전부
            # PendingRollbackError 로 즉사하고 트랜잭션도 계속 열려 있다
            # (periodic_holdings_subscribe 가 같은 이유로 rollback 한다).
            logger.warning("유니버스 스냅샷 라벨링 실패", error=f"{type(e).__name__}: {e}")
            try:
                await db.rollback()
            except Exception:
                pass


async def periodic_trade_reconciliation(
    db,
    redis_client,
    kis_stock: KisDomesticStock,
    *,
    is_mock: bool = False,
) -> None:
    """장중 60초마다 체결가 보정. 미체결 매수 강등은 10분(=10사이클) 주기."""
    from app.worker.trading.jobs.trade_reconciler import (
        escalate_unfilled_sells,
        promote_back_voided_buys,
        reconcile_today_trades,
        void_unfilled_buys,
    )

    VOID_EVERY_N_CYCLES = 10  # 60초 사이클 × 10 = 10분
    cycle = 0
    while True:
        if not is_engine_active_hours():
            wait_sec = seconds_until_engine_active()
            logger.info("체결가 보정: 장외 시간, 대기", wait_minutes=round(wait_sec / 60))
            await asyncio.sleep(wait_sec)
            continue
        await asyncio.sleep(60)
        try:
            mode = await get_trading_mode(redis_client)
            updated = await reconcile_today_trades(db, kis_stock, mode)
            # 매도 에스컬레이션 (ADR 0005) — 체결 승격 후 남은 미체결 매도만 시장가 정정
            escalated = await escalate_unfilled_sells(db, kis_stock, mode)
            cycle += 1
            voided = 0
            promoted = 0
            if cycle >= VOID_EVERY_N_CYCLES:
                # 잘못 강등된 매수 복원 → 강등 사이클 순으로: 먼저 복원, 그 후 신규 강등
                promoted = await promote_back_voided_buys(db, kis_stock, mode)
                voided = await void_unfilled_buys(db, kis_stock, mode)
                cycle = 0
            if updated or voided or promoted or escalated:
                logger.info("체결가 보정 완료", updated=updated, voided=voided, promoted=promoted, escalated=escalated)
        except asyncio.CancelledError:
            return
        except Exception as e:
            logger.debug("체결가 보정 실패", error=f"{type(e).__name__}: {e}")


async def run_representative_selector(
    session_factory,
    engine_sessions: list,
    capital_manager,
) -> None:
    """15:19/16:10에 그룹별 대표 선정 실행 + 재시작 catchup."""
    from app.common.market.calendar import is_kr_business_day
    from app.common.market.timezone import now_kst

    db = session_factory()
    engine_sessions.append(db)
    selector = EntryRepresentativeSelector(db=db, allocations=capital_manager._allocations)

    await _catchup_selection(selector)

    last_group1_date = ""
    last_group2_date = ""
    last_group1_minute = ""
    last_group2_minute = ""
    last_group1_count = -1
    last_group2_count = -1
    while True:
        try:
            now = now_kst()
            # 비영업일(주말·공휴일)에는 후보가 생성되지 않으므로 대표 선정도 스킵.
            if not is_kr_business_day(now):
                await asyncio.sleep(300)
                continue
            today = now.strftime("%Y%m%d")
            hhmm = now.hour * 100 + now.minute
            minute_key = f"{today}-{hhmm}"

            # 그룹1 (closing/breakout/pullback): 15:19~15:25 매 분 재시도.
            # KIS rate limit 등으로 closing/breakout 스캔이 15:19에 끝나지 못한 경우,
            # 늦게 저장된 후보도 1525까지 catch. select_for_group은 idempotent라
            # 이미 representative=True인 종목은 update no-op.
            if 1519 <= hhmm <= 1525 and last_group1_date != today and last_group1_minute != minute_key:
                last_group1_minute = minute_key
                count = await selector.select_for_group(GROUP_1, today)
                if count != last_group1_count:
                    logger.info("그룹1 대표 선정 (retry)", count=count, hhmm=hhmm, date=today)
                    last_group1_count = count
                if hhmm >= 1525:
                    last_group1_date = today

            # 그룹2 (swing/swing_rsi_momentum): 16:10~16:20 매 분 재시도.
            if 1610 <= hhmm <= 1620 and last_group2_date != today and last_group2_minute != minute_key:
                last_group2_minute = minute_key
                count = await selector.select_for_group(GROUP_2, today)
                if count != last_group2_count:
                    logger.info("그룹2 대표 선정 (retry)", count=count, hhmm=hhmm, date=today)
                    last_group2_count = count
                if hhmm >= 1620:
                    last_group2_date = today
        except asyncio.CancelledError:
            return
        except Exception as e:
            logger.error("대표 선정 배치 오류", error=str(e))
        await asyncio.sleep(30)


async def _catchup_selection(selector: EntryRepresentativeSelector) -> None:
    """재시작 시 놓친 배치 보정."""
    from app.common.market.calendar import is_kr_business_day
    from app.common.market.timezone import now_kst

    now = now_kst()
    # 비영업일에는 대표 선정 catchup 불필요 (당일 후보 없음).
    if not is_kr_business_day(now):
        return
    today = now.strftime("%Y%m%d")
    hhmm = now.hour * 100 + now.minute

    try:
        # 재시작 시 보정 — already_selected 검사 제거(select_for_group이 idempotent라
        # 이미 representative된 종목은 no-op). 단순히 호출만.
        if 1519 <= hhmm <= 1530:
            count = await selector.select_for_group(GROUP_1, today)
            logger.warning("catchup 그룹1 대표 선정", count=count, hhmm=hhmm)
        if 1610 <= hhmm <= 2359:
            count = await selector.select_for_group(GROUP_2, today)
            logger.warning("catchup 그룹2 대표 선정", count=count, hhmm=hhmm)
    except Exception as e:
        logger.error("catchup 대표 선정 오류", error=str(e))


async def periodic_market_index_ingest(db, kis_stock: KisDomesticStock) -> None:
    """매 영업일 1회 시장 지수(US/KR) 일봉 적재. US=FRED, KR=KIS(kis_stock).

    엔진 활성(pre-market 08:30~) 시점에 최근 7일 윈도우를 멱등 upsert 한다. pre-market
    은 전일 미국장(US 06:00 KST 마감) 이후라 당일 게이팅에 쓸 최신 US 종가를 확보한다.
    7일 윈도우는 엔진 다운/주말 갭을 자동 보정(멱등이라 중복 무해). 적재 후 다음 영업일
    pre-market 까지 대기해 하루 1회만 수행.
    """
    from datetime import timedelta

    from app.common.market.timezone import now_kst
    from app.domains.market_index.services import ALL_INDEX_CODES, MarketIndexService

    svc = MarketIndexService(db, kis_stock=kis_stock)
    while True:
        if not is_engine_active_hours():
            await asyncio.sleep(seconds_until_engine_active())
            continue
        now = now_kst()
        start = (now - timedelta(days=7)).strftime("%Y%m%d")
        end = now.strftime("%Y%m%d")
        try:
            res = await svc.ingest(ALL_INDEX_CODES, start, end)
            await db.commit()
            logger.info("시장지수 일별 적재 완료", **res)
        except asyncio.CancelledError:
            return
        except Exception as e:
            await db.rollback()
            logger.warning("시장지수 일별 적재 실패", error=f"{type(e).__name__}: {e}")
        # 하루 1회 — 다음 영업일 pre-market 까지 대기
        await asyncio.sleep(seconds_until_engine_active())
