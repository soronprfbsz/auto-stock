"""실시간 시세 수집기 (WebSocket → Redis Streams + PostgreSQL 벌크 저장)"""

import asyncio
from datetime import datetime, timedelta, timezone

import redis.asyncio as aioredis
import structlog
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.logging.scan_detail_logger import record_scan_detail
from app.common.logging.scan_logger import record_scan
from app.common.stock.resolver import ensure_stock_registered
from app.domains.screener.services import StockScreener
from app.domains.stock.models import PriceHistory
from app.external.kis.auth import KisAuth, get_trading_mode
from app.external.kis.constants import (
    MARKET_CLOSE_HOUR,
    MARKET_CLOSE_MINUTE,
    MARKET_OPEN_HOUR,
    PRE_MARKET_HOUR,
    PRE_MARKET_MINUTE,
)
from app.external.kis.ws_client import KisWebSocketClient
from app.worker.collector.handlers import MessageHandler
from app.worker.collector.subscriptions import SubscriptionManager
from app.worker.trading.core.constants import SCALPING_ENTRY_CUTOFF_HOUR, SCALPING_ENTRY_CUTOFF_MIN

logger = structlog.get_logger().bind(strategy="collector")

# DB 벌크 저장 주기 (초)
BULK_SAVE_INTERVAL_SEC = 30
# 시세 데이터 보존 기간 (일)
PRICE_HISTORY_RETENTION_DAYS = 90
# 스캘핑 후보 스크리닝 스캔의 strategy_type.
# scalping_vwap 엔진(ScalpingVwapEngine.DEFAULT_STRATEGY_TYPE)이 이 스캔을 소비하고,
# 실시간 펀넬(scan_log.routers.REALTIME_STRATEGIES)·프론트 화이트리스트가 이 값으로 카드를 표시한다.
# 세 곳이 같은 값이어야 분석>스크리닝>실시간 카드가 노출된다.
SCALPING_SCAN_STRATEGY_TYPE = "scalping_vwap"


class DataCollector:
    """실시간 시세 수집 프로세스"""

    def __init__(self, db: AsyncSession, redis_client: aioredis.Redis) -> None:
        self._db = db
        self._redis = redis_client
        self._is_running = False
        self._ws_client: KisWebSocketClient | None = None
        self._handler = MessageHandler(redis_client)
        self._sub_manager: SubscriptionManager | None = None
        self._screener: StockScreener | None = None

    def set_screener(self, screener: StockScreener) -> None:
        self._screener = screener

    async def start(self) -> None:
        """수집기 시작 (모드 변경 시 자동 재초기화)"""
        while True:
            self._is_running = True

            # 현재 거래 모드에 맞는 KIS WebSocket 연결
            mode = await get_trading_mode(self._redis)
            self._trading_mode = mode
            auth = KisAuth(redis_client=self._redis, mode=mode)
            self._ws_client = KisWebSocketClient(auth)
            self._sub_manager = SubscriptionManager(self._ws_client)
            logger.info("Data Collector 시작", mode=mode)

            # 병렬 태스크 + reload 대기
            reload_event = asyncio.Event()

            async def _reload_listener() -> None:
                pubsub = self._redis.pubsub()
                await pubsub.subscribe("engine:reload")
                try:
                    async for message in pubsub.listen():
                        if message["type"] == "message":
                            logger.info("Collector reload 신호 수신")
                            reload_event.set()
                            return
                except asyncio.CancelledError:
                    pass
                finally:
                    await pubsub.unsubscribe("engine:reload")
                    await pubsub.aclose()

            tasks = [
                asyncio.create_task(self._ws_receive_loop(), name="ws-recv"),
                asyncio.create_task(self._bulk_save_loop(), name="bulk-save"),
                asyncio.create_task(self._sync_subscription_loop(), name="sync-sub"),
                asyncio.create_task(self._external_subscribe_loop(), name="ext-sub"),
                asyncio.create_task(self._cleanup_old_prices_loop(), name="cleanup"),
                asyncio.create_task(_reload_listener(), name="reload"),
            ]

            # reload 또는 종료까지 대기
            done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for t in pending:
                t.cancel()

            if not reload_event.is_set():
                break  # reload가 아닌 종료

            # WebSocket 정리 후 새 모드로 재시작
            self._is_running = False
            if self._ws_client:
                await self._ws_client.close()
            logger.info("Collector 모드 변경으로 재초기화")

    async def stop(self) -> None:
        self._is_running = False

    async def _ws_receive_loop(self) -> None:
        """WebSocket 메시지 수신 루프"""
        while self._is_running:
            if not self._is_market_hours():
                wait_sec = self._seconds_until_market_open()
                logger.info(
                    "장외 시간, 다음 장 시작까지 대기",
                    wait_minutes=round(wait_sec / 60),
                )
                await asyncio.sleep(wait_sec)
                continue

            try:
                # should_continue: 장 마감/비영업일이 되면 connect() 내부 무한 재접속
                # 루프를 종료시켜, 위 _is_market_hours 게이트가 다음 장까지 sleep 하도록
                # 위임한다(주말·야간 24/7 KIS 접촉 차단 — IP 차단 재발 방지).
                await self._ws_client.connect(self._handler.handle, should_continue=self._is_market_hours)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("WebSocket 수신 오류", error=f"{type(e).__name__}: {e}")
                await asyncio.sleep(5)

    async def _bulk_save_loop(self) -> None:
        """DB 벌크 저장 루프 (30초 주기)"""
        while self._is_running:
            await asyncio.sleep(BULK_SAVE_INTERVAL_SEC)
            buffer = self._handler.get_and_clear_buffer()
            if not buffer:
                continue

            try:
                for item in buffer:
                    self._db.add(
                        PriceHistory(
                            stock_code=item["stock_code"],
                            price=item["price"],
                            volume=item["volume"],
                            recorded_at=datetime.fromisoformat(item["recorded_at"]),
                        )
                    )
                await self._db.commit()
                logger.info("시세 벌크 저장 완료", count=len(buffer))
            except Exception as e:
                logger.error("시세 벌크 저장 실패", error=f"{type(e).__name__}: {e}")
                await self._db.rollback()

    def _is_trading_hours(self) -> bool:
        """스크리너 호출 가능 시간: 한국 영업일의 장 개장(09:00) ~ 스캘핑 진입 마감(11:00).

        collector 스크리닝은 scalping_vwap 전용 후보 생성 경로다(SCALPING_SCAN_STRATEGY_TYPE).
        scalping_vwap 는 strategy_config.scalping_vwap.max_entry_hhmm=11:00 이후 진입을
        차단하므로, 그 시각 이후 스크리닝/구독 갱신은 무의미하고 KIS rate limit 만
        소모한다(11:00~15:05 4시간+ 낭비). 같은 시각으로 윈도우를 끊어 절감한다.

        다른 전략(daytrading/swing/closing_price 등)은 _external_subscribe_loop 로
        자기 종목을 별도 구독하므로 영향 없다. 보유 종목 시세 구독은 sub_manager 가
        유지하고 ws_receive_loop 는 _is_market_hours(15:30) 로 게이팅되므로 매도 tick
        수신도 11:00 이후 정상 작동한다.
        """
        from app.common.market.calendar import is_kr_business_day
        from app.common.market.timezone import now_kst as _now_kst

        now_kst = _now_kst()
        if not is_kr_business_day(now_kst):
            return False
        t = now_kst.hour * 60 + now_kst.minute
        return MARKET_OPEN_HOUR * 60 <= t < SCALPING_ENTRY_CUTOFF_HOUR * 60 + SCALPING_ENTRY_CUTOFF_MIN

    async def _is_scalping_active(self) -> bool:
        """scalping_vwap 전략이 활성일 때만 collector 스크리닝을 돈다.

        이 스크리닝은 scalping_vwap 전용 후보 생성 경로(SCALPING_SCAN_STRATEGY_TYPE)이고,
        그 후보를 소비하는 엔진은 strategy_config.is_active 로만 기동된다. 전략이 비활성이면
        아무도 소비하지 않는 후보를 만들며 KIS rate limit·DB·WebSocket 구독만 소모하므로
        스크리닝 자체를 건너뛴다 (전략 비활성 = 관련 활동 완전 정지).
        """
        from app.domains.setting.repositories import SettingRepository

        repo = SettingRepository(self._db)
        active_configs = await repo.find_active_strategy_configs("strategy")
        return any(c.config.get("strategy_type") == SCALPING_SCAN_STRATEGY_TYPE for c in active_configs)

    async def _sync_subscription_loop(self) -> None:
        """구독 동기화 루프 — 스크리너 결과 기반 (시작 시 즉시 1회 실행)"""
        first_run = True
        while self._is_running:
            interval = self._screener.polling_interval if self._screener else 120
            if first_run:
                await asyncio.sleep(3)  # WebSocket 연결 안정화 대기
                first_run = False
            else:
                await asyncio.sleep(interval)
            try:
                if self._screener and self._is_trading_hours() and await self._is_scalping_active():
                    candidates = await self._screener.screen_once()
                    new_codes = {c.stock_code for c in candidates} if candidates else set()
                    await self._sub_manager.replace_internal(new_codes)

                    passed = len(candidates) if candidates else 0
                    total = self._screener.last_total_checked
                    scan_log = await record_scan(
                        self._db,
                        SCALPING_SCAN_STRATEGY_TYPE,
                        total_checked=total,
                        candidates_passed=passed,
                        filter_passed=passed,
                        message=f"{total}종목 스캔 → {passed}건 후보",
                        trading_mode=self._trading_mode,
                    )

                    if candidates and scan_log and scan_log.id:
                        from uuid import uuid4

                        for c in candidates:
                            await ensure_stock_registered(self._db, c.stock_code, c.stock_name)
                            # 종목별 당일 단일 pipeline_id 유지 — 반복 candidate가 UI에서
                            # 여러 파이프라인으로 쪼개지는 문제 방지.
                            # Redis에 있으면 재사용, 없으면 새로 생성 + TTL 30분으로 저장.
                            redis_key = f"pipeline:scalping:{c.stock_code}"
                            existing = await self._redis.get(redis_key)
                            if existing:
                                pipe_id = existing.decode() if isinstance(existing, bytes) else str(existing)
                                # TTL 연장 (스캔이 계속되면 파이프라인 유효 유지)
                                await self._redis.expire(redis_key, 1800)
                            else:
                                pipe_id = str(uuid4())
                                await self._redis.set(redis_key, pipe_id, ex=1800)
                            await record_scan_detail(
                                self._db,
                                scan_log_id=scan_log.id,
                                stock_code=c.stock_code,
                                stock_name=c.stock_name,
                                phase="candidate",
                                score=None,
                                detail=(
                                    f"등락률={c.change_rate:+.1%} "
                                    f"거래량변화={c.volume_change_rate:.0f}% "
                                    f"| 틱 감시 등록 — 지표 신호 대기 중"
                                ),
                                price_at_event=c.current_price,
                                context={
                                    "volume_change_rate": c.volume_change_rate,
                                    "change_rate": c.change_rate,
                                },
                                strategy_type=SCALPING_SCAN_STRATEGY_TYPE,
                                trading_mode=self._trading_mode,
                                pipeline_id=pipe_id,
                            )
                        await self._db.commit()
                else:
                    # 스크리닝을 건너뛰면 autobegin 트랜잭션을 정리한다 —
                    # _is_scalping_active 의 SELECT 가 세션을 idle-in-transaction 으로
                    # 남길 수 있어 다음 루프까지 누수되는 것을 막는다.
                    await self._db.rollback()
            except Exception as e:
                logger.error("구독 동기화 실패", error=str(e))
                # 실패한 트랜잭션 정리 — 세션을 다음 루프에서 재사용 가능하게 복구
                try:
                    await self._db.rollback()
                except Exception:
                    pass

    async def _external_subscribe_loop(self) -> None:
        """외부 전략 엔진의 구독 요청 수신 — Redis Pub/Sub 기반.

        external 구독으로 등록되므로 screener 의 internal 교체에 영향받지 않는다
        (holdings/daytrading 가 구독한 종목은 빈 screener 결과에도 살아남음).
        """
        import hashlib
        import json
        from time import time as time_now

        from app.worker.trading.core.defaults import SUBSCRIBE_REQUEST_CHANNEL

        pubsub = self._redis.pubsub()
        await pubsub.subscribe(SUBSCRIBE_REQUEST_CHANNEL)

        # 최근 구독 요청 메모리 (중복 방지)
        recent_requests: dict[tuple[str, str], float] = {}

        try:
            async for message in pubsub.listen():
                if not self._is_running:
                    break
                if message["type"] != "message":
                    continue
                try:
                    data = json.loads(message["data"])
                    codes = data.get("codes", [])
                    source = data.get("source", "unknown")
                    is_force = data.get("force", False)

                    if not codes or not self._sub_manager:
                        continue

                    # 중복 요청 필터 (같은 코드 조합은 3초 내 1회만, force 플래그 제외)
                    codes_hash = hashlib.md5(str(sorted(codes)).encode()).hexdigest()
                    now = time_now()

                    if not is_force:
                        req_key = (source, codes_hash)
                        if req_key in recent_requests:
                            if now - recent_requests[req_key] < 3:
                                continue
                        recent_requests[req_key] = now

                    added: list[str] = []
                    for code in codes:
                        ok = await self._sub_manager.add_external(code)
                        if ok:
                            added.append(code)

                    if added:
                        logger.info(
                            "외부 구독 요청 처리",
                            source=source,
                            added=len(added),
                            total=self._sub_manager.subscribed_count,
                            force=is_force,
                            strategy="collector",
                        )
                except Exception as e:
                    logger.warning("외부 구독 요청 처리 실패", error=str(e), strategy="collector")
        except asyncio.CancelledError:
            pass
        finally:
            await pubsub.unsubscribe(SUBSCRIBE_REQUEST_CHANNEL)
            await pubsub.aclose()

    async def _cleanup_old_prices_loop(self) -> None:
        """시세 데이터 정리 루프 — 일 1회 장 마감 후 90일 이상 된 데이터 삭제"""
        from app.common.market.timezone import KST as _KST

        cleaned_today = ""
        while self._is_running:
            await asyncio.sleep(300)  # 5분마다 체크
            now_kst = datetime.now(_KST)
            today = now_kst.strftime("%Y-%m-%d")
            # 16:30 이후, 오늘 아직 정리 안 했으면 실행
            if now_kst.hour == 16 and now_kst.minute >= 30 and cleaned_today != today:
                try:
                    cutoff = datetime.now(timezone.utc) - timedelta(days=PRICE_HISTORY_RETENTION_DAYS)
                    result = await self._db.execute(delete(PriceHistory).where(PriceHistory.created_at < cutoff))
                    await self._db.commit()
                    deleted = result.rowcount
                    if deleted > 0:
                        logger.info(
                            "시세 데이터 정리 완료",
                            deleted=deleted,
                            retention_days=PRICE_HISTORY_RETENTION_DAYS,
                        )
                except Exception as e:
                    logger.error("시세 데이터 정리 실패", error=str(e))
                    await self._db.rollback()
                cleaned_today = today

    def _is_market_hours(self) -> bool:
        """현재 장 운영시간인지 확인 (KST, 한국 영업일 기준)."""
        from app.common.market.calendar import is_kr_business_day
        from app.common.market.timezone import now_kst as _now_kst

        now_kst = _now_kst()
        if not is_kr_business_day(now_kst):
            return False
        hour, minute = now_kst.hour, now_kst.minute
        t = hour * 60 + minute
        pre_open = PRE_MARKET_HOUR * 60 + PRE_MARKET_MINUTE
        close = MARKET_CLOSE_HOUR * 60 + MARKET_CLOSE_MINUTE + 30  # 시간외 30분 포함
        return pre_open <= t <= close

    @staticmethod
    def _seconds_until_market_open() -> int:
        """다음 영업일 PRE_MARKET 까지 남은 초를 계산한다 (주말·공휴일 스킵)."""
        from app.common.market.calendar import is_kr_business_day
        from app.common.market.timezone import now_kst as _now_kst

        now = _now_kst()

        # 오늘 PRE_MARKET 시각
        target = now.replace(hour=PRE_MARKET_HOUR, minute=PRE_MARKET_MINUTE, second=0, microsecond=0)
        if now >= target or not is_kr_business_day(now):
            target += timedelta(days=1)
        # 주말·공휴일 스킵
        while not is_kr_business_day(target):
            target += timedelta(days=1)

        delta = (target - now).total_seconds()
        # 최소 60초, 최대 24시간 (긴 연휴는 다음 cycle 에 다시 계산되며 정확성은 유지됨)
        return max(60, min(int(delta), 86400))
