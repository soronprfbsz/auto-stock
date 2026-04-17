"""ScalpingMomentumEngine — 5분봉 모멘텀 스캘핑 실거래 엔진.

architect 설계서 §10 + PM 오버라이드 반영. scalping/TradingEngine 의 tick 루프
패턴을 참고하되 다음 차이를 둔다:

    - 1분봉 → 5분봉 aggregator (FiveMinuteAggregator)
    - 진입 판정: _strategy.detect → EntryRuleEvaluator (8 AND)
    - 매도 판정: ATR 기반 → MomentumExitManager (고정 손절 + 분할/트레일링/시그널)
    - AI / 레짐 / 품질 필터 제거
    - on_exit_filled 자동 바인딩 (PM G2 pnl 기록 + PartialExitManager 전이)
    - 지수 급락 감지 시 전량 청산 (reason=index_crash)
    - EOD 15:20 이후 전량 청산 (reason=eod)

본 엔진의 tick 공급원은 기존 scalping 과 동일한 Redis stream "stream:market:tick"
이다. 즉 콜렉터가 넣는 동일 틱을 같이 구독한다. 스크리너는 최근 ScanLog 에서
scalping_momentum 용 candidate 를 읽어 진입 유니버스를 결정한다 (없으면 보유 종목
만 관리).
"""

from __future__ import annotations

import asyncio
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any

import redis.asyncio as aioredis
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.logging.scan_detail_logger import record_scan_detail
from app.common.market.calendar import is_kr_business_day
from app.common.market.timezone import KST
from app.common.stock.resolver import resolve_stock_name
from app.domains.scan_log.models import ScanLog
from app.worker.trading.core.defaults import (
    BUY_SUCCESS_STATUSES,
    MAX_CANDLES_TRACKED,
    SELL_SUCCESS_STATUSES,
    STREAM_KEY,
)
from app.worker.trading.core.engine_base import EngineBase
from app.worker.trading.executor.risk_manager import calculate_net_profit
from app.worker.trading.strategy.scalping_momentum.candle import Candle5m, FiveMinuteAggregator
from app.worker.trading.strategy.scalping_momentum.config import ScalpingMomentumConfig
from app.worker.trading.strategy.scalping_momentum.daily_reset import DailyRiskState
from app.worker.trading.strategy.scalping_momentum.entry_rules import (
    EntryContext,
    EntryRuleEvaluator,
)
from app.worker.trading.strategy.scalping_momentum.exit_rules import (
    MomentumExitManager,
    SignalExitInputs,
)
from app.worker.trading.strategy.scalping_momentum.indicators import (
    avg_volume_last_n,
    compute_rsi,
    sma,
)
from app.worker.trading.strategy.scalping_momentum.partial_exit import (
    ExitSignal,
    PartialExitManager,
)
from app.worker.trading.strategy.scalping_momentum.screener import MomentumScreener
from app.worker.trading.strategy.scalping_momentum.session import SessionClassifier, SessionState

logger = structlog.get_logger()

CONSUMER_GROUP = "scalping-momentum-engine"
CONSUMER_NAME = "engine-1"
TICK_INTERVAL_SEC = 5
HOLDING_CHECK_INTERVAL_SEC = 30
INDEX_CRASH_CACHE_KEY = "momentum:index:kospi_change_rate"
INDEX_CRASH_CACHE_TTL_SEC = 60
DEFAULT_INDEX_CRASH_PCT = -0.01


class ScalpingMomentumEngine(EngineBase):
    """5분봉 모멘텀 스캘핑 엔진 — 모의투자 직행."""

    def __init__(
        self,
        db: AsyncSession,
        redis_client: aioredis.Redis,
        strategy_config: dict | None = None,
        order_gateway: Any | None = None,
        capital_manager: Any | None = None,
    ) -> None:
        super().__init__(
            db,
            redis_client,
            strategy_config=strategy_config,
            order_gateway=order_gateway,
            capital_manager=capital_manager,
            default_strategy_type="scalping_momentum",
        )
        self._config: ScalpingMomentumConfig | None = None
        self._session_classifier: SessionClassifier | None = None
        self._entry_evaluator: EntryRuleEvaluator | None = None
        self._partial_manager: PartialExitManager | None = None
        self._exit_manager: MomentumExitManager | None = None
        self._daily_risk: DailyRiskState | None = None
        self._screener: MomentumScreener | None = None

        # 종목별 5분봉 버퍼
        self._candles: dict[str, FiveMinuteAggregator] = {}
        self._prev_acc_volume: dict[str, int] = {}
        self._prev_close_cache: dict[str, float] = {}
        self._prior_5d_high_cache: dict[str, float] = {}
        self._day_high_cache: dict[str, float] = {}
        # 일봉 기반 MA 정배열 캐시 (스크리닝 용도 — 5분봉 MA60은 5시간 소요라 비현실적)
        self._daily_ma_cache: dict[str, tuple[float, float, float]] = {}  # code → (ma5, ma20, ma60)
        # 파이프라인 연결: candidate → 이후 단계 그룹핑을 위한 pipeline_id 매핑
        self._pipeline_ids: dict[str, str] = {}  # stock_code → pipeline_id
        # 종목별 진입 시점 거래량 (signal_exit 판정용)
        self._entry_volume: dict[str, int] = {}
        # 진입 거부 반복 로그 방지 — {stock_code:reason} → last_candle_timestamp
        self._entry_reject_cache: dict[str, object] = {}
        self._index_crash_pct: float = DEFAULT_INDEX_CRASH_PCT

        # 자정 롤오버 감지용 — daily cache (prior_5d_high + prev_close) 가 로드된 날짜
        self._daily_cache_date: date | None = None

        # 종목별 tick 직렬화 lock + 재진입 쿨다운 (scalping 엔진 패턴 포팅)
        self._stock_locks: dict[str, asyncio.Lock] = {}
        self._reentry_block_until: dict[str, datetime] = {}
        # seeds.py 에서 재활용하는 쿨다운 값. scalping 의 15/3분 기본을 그대로 쓴다.
        self._stop_loss_reentry_cooldown_min: int = 15
        self._fast_fail_reentry_cooldown_min: int = 3

    # ── 설정 로드 ──

    async def _load_config(self) -> None:
        if self._injected_config:
            raw = self._injected_config
        else:
            from app.domains.setting.repositories import SettingRepository

            repo = SettingRepository(self._db)
            cfg_model = await repo.find_active_strategy_config("strategy")
            raw = cfg_model.config if cfg_model else None

        if not raw:
            raise RuntimeError("scalping_momentum 설정이 없습니다")

        self._config = ScalpingMomentumConfig.from_dict(raw)
        self._parse_common_position_sizing(raw)

        self._session_classifier = SessionClassifier(self._config.sessions, self._config.eod_force_exit)
        self._entry_evaluator = EntryRuleEvaluator(self._config.entry)

        trailing = self._config.exit_rules.trailing_stop
        trailing_pct = trailing.pct if trailing.pct is not None else -0.005
        self._partial_manager = PartialExitManager(
            levels=self._config.exit_rules.partial_take_profit.levels,
            trailing_pct=trailing_pct,
        )
        self._exit_manager = MomentumExitManager(self._config.exit_rules, self._partial_manager)

        dr = self._config.daily_risk
        self._daily_risk = DailyRiskState(
            self._redis,
            strategy_type=self._strategy_type,
            daily_loss_halt_pct=dr.daily_loss_halt_pct,
            consecutive_losses_for_halt=dr.consecutive_losses_for_halt,
            next_day_size_reduction=dr.next_day_size_reduction,
            weekly_loss_halt_pct=dr.weekly_loss_halt_pct,
        )
        self._screener = MomentumScreener(self._config.screener)

        # 지수 급락 임계값은 custom.index_crash_exit_pct 에서 로드 (기본 -0.01)
        custom = self._config.exit_rules.custom or {}
        if isinstance(custom, dict):
            self._index_crash_pct = float(custom.get("index_crash_exit_pct", DEFAULT_INDEX_CRASH_PCT))

        logger.info(
            "scalping_momentum 설정 로드 완료",
            capital_pct=self._config.capital_allocation_pct,
            max_holdings=self._config.risk.max_concurrent_holdings,
            sessions=[s.name for s in self._config.sessions],
            index_crash_pct=self._index_crash_pct,
        )

    # ── pre-load (PM G4) ──

    async def _preload_5min_history(self, codes: list[str] | None = None) -> None:
        """당일 전체 1분봉을 KIS API로 수집 → 5분봉으로 집계해 buffer에 seed.

        엔진 시작 시, 또는 장중 신규 candidate 발견 시 호출.
        `get_today_full_minutes` 가 페이지네이션으로 당일 전체 분봉을 가져오므로
        min_data_length 충족이 가능하다. 실패해도 엔진은 계속 동작.
        """
        if not self._kis_stock:
            return
        try:
            if codes is None:
                codes = await self._load_candidate_codes()
            if not codes:
                return

            loaded = 0
            for code in codes:
                if code in self._candles and self._candles[code].candle_count >= (
                    self._config.min_data_length if self._config else 20
                ):
                    continue  # 이미 충분한 buffer 보유 — 재로드 불필요
                try:
                    minutes = await self._kis_stock.get_today_full_minutes(code)
                    if not minutes:
                        continue
                    # get_today_full_minutes 는 이미 시간순(오래된→최신) 정렬됨
                    ordered = [m for m in minutes if len(m.time) >= 4]
                    if not ordered:
                        continue
                    candles_5m = _bucket_minutes_into_5min(ordered)
                    if not candles_5m:
                        continue
                    agg = FiveMinuteAggregator(max_candles=MAX_CANDLES_TRACKED)
                    agg.preload(candles_5m)
                    self._candles[code] = agg
                    loaded += 1
                except Exception as e:
                    logger.warning(
                        "scalping_momentum 분봉 pre-load 실패",
                        stock_code=code,
                        error=str(e),
                    )
            if loaded:
                logger.info(
                    "scalping_momentum 5분봉 pre-load 완료",
                    stocks=loaded,
                    bars={k: v.candle_count for k, v in list(self._candles.items())[:5]},
                )
        except Exception as e:
            logger.warning("scalping_momentum pre-load 전체 실패 (무시)", error=str(e))

    async def _preload_prior_5d_highs(self, codes: list[str]) -> None:
        """전일까지 일봉 데이터로 prior_5d_high + prev_close + 일봉 MA(5/20/60) 캐시.

        KIS `get_daily_price(period='D')` 는 최신→과거 순으로 최대 100건 반환.
        daily[0] = 당일(또는 최근 거래일), daily[1:] = 이전 거래일.

        일봉 MA 정배열 판정용 데이터도 여기서 함께 계산해 _daily_ma_cache에 저장.
        (5분봉 MA60은 300분=5시간 소요라 비현실적 — 일봉 MA가 문서 스크리닝 의도에 부합)
        """
        if not self._kis_stock or not codes:
            return

        loaded = 0
        for code in codes:
            try:
                daily = await self._kis_stock.get_daily_price(code, period="D")
                if not daily:
                    continue
                # [0] 은 당일 — 제외. [1:] = 이전 거래일.
                prior = daily[1:]
                if not prior:
                    continue

                # prior_5d_high: 직전 5거래일 고가 max
                prior5 = prior[:5]
                high_max = max(float(d.high_price) for d in prior5 if d.high_price > 0)
                if high_max > 0:
                    self._prior_5d_high_cache[code] = high_max

                # 전일 종가
                prev_close = float(prior[0].close_price) if prior[0].close_price > 0 else 0.0
                if prev_close > 0:
                    self._prev_close_cache[code] = prev_close

                # 일봉 MA 정배열 캐시 (MA5/MA20/MA60)
                closes = [float(d.close_price) for d in reversed(prior) if d.close_price > 0]
                if len(closes) >= 60:
                    ma5 = sum(closes[-5:]) / 5
                    ma20 = sum(closes[-20:]) / 20
                    ma60 = sum(closes[-60:]) / 60
                    self._daily_ma_cache[code] = (ma5, ma20, ma60)
                elif len(closes) >= 20:
                    ma5 = sum(closes[-5:]) / 5
                    ma20 = sum(closes[-20:]) / 20
                    self._daily_ma_cache[code] = (ma5, ma20, 0.0)

                if high_max > 0 or prev_close > 0:
                    loaded += 1
            except Exception as e:
                logger.warning(
                    "scalping_momentum prior_5d_high 로드 실패",
                    stock_code=code,
                    error=str(e),
                )
        if loaded:
            logger.info(
                "scalping_momentum daily cache 로드 완료",
                stocks=loaded,
                ma_cached=len(self._daily_ma_cache),
                sample_high={k: self._prior_5d_high_cache[k] for k in list(self._prior_5d_high_cache)[:3]},
                sample_prev={k: self._prev_close_cache[k] for k in list(self._prev_close_cache)[:3]},
            )
        self._daily_cache_date = datetime.now(KST).date()

    async def _maybe_rollover_daily_cache(self) -> None:
        """KST 날짜가 바뀌었으면 prior_5d_high / prev_close 캐시를 비우고 재로드.

        `start()` 루프의 session classify 직전에 1회씩 호출된다. 재로드 대상
        종목은 이미 구독 중인 candidate 리스트 (`_load_candidate_codes`). API 실패
        시에도 엔진은 계속 동작하되 해당 종목은 저항 돌파 / 전일 대비 조건이
        부정확해질 수 있다.
        """
        today = datetime.now(KST).date()
        if self._daily_cache_date == today:
            return
        logger.info(
            "scalping_momentum 자정 롤오버 — daily cache 재로드",
            old_date=str(self._daily_cache_date),
            new_date=str(today),
        )
        self._prior_5d_high_cache.clear()
        self._prev_close_cache.clear()
        self._daily_ma_cache.clear()
        self._daily_cache_date = today
        # 재로드 대상: 최근 ScanLog candidate + 현재 보유 종목
        try:
            codes = set(await self._load_candidate_codes())
            holdings = await self._portfolio.get_holdings()
            for h in holdings:
                if h.strategy_type == self._strategy_type:
                    codes.add(h.stock_code)
            if codes:
                await self._preload_prior_5d_highs(sorted(codes))
        except Exception:
            logger.exception("scalping_momentum 자정 롤오버 재로드 실패")

    # ── 종목별 lock + 재진입 쿨다운 (scalping 엔진 패턴 포팅) ──

    def _get_stock_lock(self, stock_code: str) -> asyncio.Lock:
        """종목별 tick 직렬화 lock. 필요 시 지연 생성."""
        lock = self._stock_locks.get(stock_code)
        if lock is None:
            lock = asyncio.Lock()
            self._stock_locks[stock_code] = lock
        return lock

    def _can_open_position(self, stock_code: str) -> tuple[bool, str]:
        """재진입 쿨다운 체크. (허용, 사유)."""
        blocked_until = self._reentry_block_until.get(stock_code)
        if blocked_until and datetime.now(timezone.utc) < blocked_until:
            remaining = int((blocked_until - datetime.now(timezone.utc)).total_seconds() // 60) + 1
            return False, f"재진입 대기 중 ({remaining}분)"
        return True, "ok"

    def _record_exit_for_cooldown(self, stock_code: str, exit_reason: str, pnl_pct: float | None) -> None:
        """exit 체결 후 재진입 쿨다운 등록.

        scalping 패턴과 동일:
          - 수익 청산 (partial_tp_*, trailing_stop) → 쿨다운 없음 (즉시 재진입 허용)
          - time_exit / signal_exit_* → fast_fail_reentry_cooldown (기본 3분)
          - stop_loss / eod / index_crash → stop_loss_reentry_cooldown (기본 15분)
          - pnl_pct 가 양수이면 (=실제로 수익) 쿨다운 걸지 않음
        """
        if exit_reason.startswith("partial_tp") or exit_reason == "trailing_stop":
            return
        if pnl_pct is not None and pnl_pct >= 0:
            return
        if exit_reason.startswith("time_exit") or exit_reason.startswith("signal_exit"):
            cooldown_min = self._fast_fail_reentry_cooldown_min
        else:
            cooldown_min = self._stop_loss_reentry_cooldown_min
        if cooldown_min <= 0:
            return
        self._reentry_block_until[stock_code] = datetime.now(timezone.utc) + timedelta(minutes=cooldown_min)

    async def _load_candidate_codes(self) -> list[str]:
        """최근 scalping_momentum ScanLog candidate 목록. 없으면 빈 리스트."""
        try:
            recent = (
                await self._db.execute(
                    select(ScanLog)
                    .where(
                        ScanLog.strategy_type == self._strategy_type,
                        ScanLog.trading_mode == self._trading_mode,
                    )
                    .order_by(ScanLog.scanned_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if not recent:
                return []
            from app.domains.scan_detail.models import ScanDetail

            details = (
                (
                    await self._db.execute(
                        select(ScanDetail).where(
                            ScanDetail.scan_log_id == recent.id,
                            ScanDetail.phase == "candidate",
                        )
                    )
                )
                .scalars()
                .all()
            )
            return [d.stock_code for d in details]
        except Exception:
            return []

    async def _produce_candidates_once(self) -> list[str]:
        """블로커 1: scalping_momentum candidate 1회 생산.

        `candidate_producer.produce_candidates` 를 호출해 ScanLog 기록 + 구독
        요청 publish 까지 수행. 엔진은 KIS/DB/Redis 주입만 담당.
        """
        if not self._kis_stock or not self._config:
            return []
        from app.worker.trading.strategy.scalping_momentum.candidate_producer import (
            produce_candidates,
        )

        result = await produce_candidates(
            self._db,
            self._redis,
            self._kis_stock,
            self._config.screener,
            self._trading_mode,
        )
        # candidate → 이후 단계 파이프라인 연결용 pipeline_id 저장
        self._pipeline_ids.update(result.pipeline_ids)
        return result.codes

    # ── 메인 루프 ──

    async def start(self) -> None:  # pragma: no cover - 외부 I/O 의존
        try:
            await self._load_config()
            await self._init_kis()
            # closed 세션(장 마감 후)에서만 preload 스킵. pre_open/morning 등에서는 실행.
            startup_session = self._session_classifier.classify(datetime.now(KST)) if self._session_classifier else None
            if startup_session and startup_session.name == "closed":
                logger.info("scalping_momentum 장외 시작 — preload 스킵 (다음 세션에서 로드)")
            else:
                await self._preload_5min_history()
                initial_codes = await self._produce_candidates_once()
                if initial_codes:
                    await self._preload_prior_5d_highs(initial_codes)
            await self._partial_manager.restore_state(self._db, self._strategy_type, self._trading_mode)
            await self._daily_risk.load()
            # 전일 이전 매수 잔여분(intraday carry-over) 강제 청산 — 엔진 시작 직후
            await self._force_close_carryover_holdings()
        except Exception:
            logger.exception("scalping_momentum 초기화 실패 — 엔진 중단")
            return

        self._is_running = True
        logger.info("scalping_momentum 엔진 시작", mode=self._trading_mode)

        try:
            await self._redis.xgroup_create(STREAM_KEY, CONSUMER_GROUP, id="0", mkstream=True)
        except Exception:
            pass  # 이미 존재

        last_holding_check: float = 0.0
        last_candidate_scan: float = time.monotonic()
        while self._is_running:
            try:
                now = datetime.now(KST)
                if not is_kr_business_day(now):
                    await asyncio.sleep(60)
                    continue
                # 자정 롤오버 감지 → daily cache 재로드
                await self._maybe_rollover_daily_cache()
                session = self._session_classifier.classify(now)

                # EOD 윈도우: 전 종목 강제 청산
                if session.is_eod_exit_window:
                    await self._force_close_all(reason="eod")
                    await asyncio.sleep(TICK_INTERVAL_SEC)
                    continue

                # 보유 종목 유무 — 지수급락/보유폴링 게이팅용 (COUNT 1회)
                has_holdings = (await self._portfolio.get_holdings_count()) > 0

                # 지수 급락 감지 (보유 종목 있을 때만 의미있음 — 없으면 KIS 호출 자체 스킵)
                if has_holdings and await self._is_index_crashing():
                    await self._force_close_all(reason="index_crash")
                    await asyncio.sleep(TICK_INTERVAL_SEC)
                    continue

                # 보유 종목 주기 체크 (틱 미수신 종목 대비) — 보유 없으면 스킵
                now_mono = time.monotonic()
                if has_holdings and now_mono - last_holding_check >= HOLDING_CHECK_INTERVAL_SEC:
                    last_holding_check = now_mono
                    try:
                        await self._check_held_positions()
                    except Exception:
                        logger.exception("scalping_momentum 보유종목 주기 체크 실패")

                # candidate producer + preload — closed 세션에서만 스킵 (pre_open에서도 준비 허용)
                rescan_interval = self._config.screener.rescan_interval_sec if self._config else 60
                if session.name != "closed" and now_mono - last_candidate_scan >= rescan_interval:
                    last_candidate_scan = now_mono
                    try:
                        new_codes = await self._produce_candidates_once()
                        # 신규 종목: prior_5d_high + 5분봉 history 동시 로드
                        missing_high = [c for c in new_codes if c not in self._prior_5d_high_cache]
                        min_len = self._config.min_data_length if self._config else 20
                        missing_candle = [
                            c for c in new_codes if c not in self._candles or self._candles[c].candle_count < min_len
                        ]
                        if missing_high:
                            await self._preload_prior_5d_highs(missing_high)
                        if missing_candle:
                            await self._preload_5min_history(missing_candle)
                    except Exception:
                        logger.exception("scalping_momentum candidate 생산 실패")

                # Redis stream 에서 틱 수신
                messages = await self._redis.xreadgroup(
                    CONSUMER_GROUP,
                    CONSUMER_NAME,
                    {STREAM_KEY: ">"},
                    count=10,
                    block=1000,
                )
                for _stream, entries in messages:
                    for msg_id, data in entries:
                        try:
                            await self._process_tick(data, session)
                        except Exception:
                            logger.exception("scalping_momentum 틱 처리 에러")
                        await self._redis.xack(STREAM_KEY, CONSUMER_GROUP, msg_id)
            except asyncio.CancelledError:
                break
            except Exception:
                import traceback as _tb

                logger.error("scalping_momentum tick 루프 에러", traceback=_tb.format_exc())
                await asyncio.sleep(1)

        logger.info("scalping_momentum 엔진 정지")

    # ── 틱 처리 ──

    async def _process_tick(self, data: dict, session: SessionState) -> None:
        stock_code = (
            data.get(b"stock_code", b"").decode()
            if isinstance(data.get(b"stock_code", None), bytes)
            else data.get("stock_code", "")
        )
        raw_price = data.get(b"current_price", data.get("current_price", 0))
        raw_vol = data.get(b"accumulated_volume", data.get("accumulated_volume", 0))
        try:
            current_price = int(raw_price)
            accumulated_volume = int(raw_vol)
        except (ValueError, TypeError):
            return
        if not stock_code or current_price <= 0:
            return

        # 종목별 lock 으로 직렬화 — 동일 종목 동시 진입/이탈 판정 경쟁 제거
        async with self._get_stock_lock(stock_code):
            # 누적 거래량 → 구간 거래량
            prev_acc = self._prev_acc_volume.get(stock_code, 0)
            if prev_acc > 0 and accumulated_volume >= prev_acc:
                interval_volume = accumulated_volume - prev_acc
            else:
                fallback = data.get(b"volume", data.get("volume", 0))
                try:
                    interval_volume = int(fallback)
                except (ValueError, TypeError):
                    interval_volume = 0
            self._prev_acc_volume[stock_code] = accumulated_volume

            # 5분봉 버퍼 초기화 (신규 종목)
            if stock_code not in self._candles:
                self._candles[stock_code] = FiveMinuteAggregator(max_candles=MAX_CANDLES_TRACKED)
            agg = self._candles[stock_code]
            agg.update(float(current_price), interval_volume)

            # 당일 고가 추적
            prev_day_high = self._day_high_cache.get(stock_code, 0.0)
            if current_price > prev_day_high:
                self._day_high_cache[stock_code] = float(current_price)

            holding = await self._portfolio.get_holding(stock_code)

            # 1. 보유 종목이면 exit 판정 우선
            if holding and holding.strategy_type == self._strategy_type:
                if self._is_sell_pending(stock_code):
                    return
                await self._maybe_exit_holding(holding, float(current_price), agg=agg)
                return

            # 2. 미보유 → 진입 평가
            if not session.entry_allowed:
                return
            # 5분봉 충분치 않으면 진입 평가 불가 (indicators 가 None 반환)
            if agg.candle_count < (self._config.min_data_length if self._config else 20):
                return
            await self._maybe_enter_new_position(stock_code, float(current_price), agg, session)

    # ── 진입 판정 + 실행 ──

    async def _maybe_enter_new_position(
        self,
        stock_code: str,
        current_price: float,
        agg: FiveMinuteAggregator,
        session: SessionState,
    ) -> None:
        if self._daily_risk is None or self._entry_evaluator is None or self._config is None:
            return

        # daily/weekly halt 체크
        can_enter, halt_reason = await self._daily_risk.can_enter()
        if not can_enter:
            logger.debug("scalping_momentum 진입 차단 (halt)", reason=halt_reason)
            await self._log_scan_phase(
                stock_code,
                "daily_halt_block",
                block_reason=halt_reason,
                price_at_event=int(current_price),
            )
            return

        # 종목별 재진입 쿨다운 체크
        allowed, cd_reason = self._can_open_position(stock_code)
        if not allowed:
            logger.debug("scalping_momentum 재진입 쿨다운", stock_code=stock_code, reason=cd_reason)
            await self._log_scan_phase(
                stock_code,
                "cooldown_block",
                block_reason=cd_reason,
                price_at_event=int(current_price),
            )
            return

        holdings_count = await self._portfolio.get_holdings_count()
        max_h = self._config.risk.max_concurrent_holdings
        if holdings_count >= max_h:
            await self._log_scan_phase(
                stock_code,
                "risk_block",
                block_reason=f"동시 보유 한도 초과 ({holdings_count}/{max_h})",
                price_at_event=int(current_price),
            )
            return

        # 전일 종가 확보 — 캐시 우선, 없으면 KIS price
        prev_close = await self._resolve_prev_close(stock_code, current_price)
        if prev_close <= 0:
            return

        # 지표 계산
        closes = agg.get_closes()
        volumes = agg.get_volumes()
        last_candle = agg.last_candle
        if last_candle is None:
            return

        # MA 정배열: 일봉 기반 캐시 사용 (문서 §01 스크리닝 의도에 부합)
        # 5분봉 MA60은 300분(5시간) 소요라 당일 내 계산 불가능 → 일봉 MA로 대체
        daily_ma = self._daily_ma_cache.get(stock_code)
        if daily_ma:
            d_ma5, d_ma20, d_ma60 = daily_ma
        else:
            d_ma5, d_ma20, d_ma60 = None, None, None

        ctx = EntryContext(
            stock_code=stock_code,
            now=datetime.now(KST),
            current_price=current_price,
            prev_close=prev_close,
            last_candle_open=last_candle.open,
            last_candle_close=last_candle.close,
            vwap=agg.intraday_vwap(),
            rsi=compute_rsi(closes, period=14),
            ma5=d_ma5,
            ma20=d_ma20,
            ma60=d_ma60,
            day_high_before_last_bar=max(self._day_high_cache.get(stock_code, 0.0), last_candle.high),
            prior_5d_high=self._prior_5d_high_cache.get(stock_code, 0.0),
            volume_last_bar=last_candle.volume,
            volume_avg_20bar=avg_volume_last_n(volumes[:-1], self._config.volume_lookback_bars),
            sector_etf_change_pct=None,  # PM G3
            session=session,
        )
        decision = self._entry_evaluator.evaluate(ctx)

        if not decision.approved:
            # 같은 사유 반복 로그 방지 — 5분봉 바뀌기 전까지 스킵
            cache_key = f"{stock_code}:{decision.reason}"
            last_candle_ts = getattr(last_candle, "timestamp", None)
            prev_reject = self._entry_reject_cache.get(cache_key)
            if prev_reject and prev_reject == last_candle_ts:
                return  # 이미 같은 캔들에서 같은 사유로 기록함
            self._entry_reject_cache[cache_key] = last_candle_ts

            logger.debug(
                "scalping_momentum 진입 실패",
                stock_code=stock_code,
                reason=decision.reason,
            )
            await self._log_scan_phase(
                stock_code,
                "entry_rejected",
                block_reason=decision.reason,
                price_at_event=int(current_price),
            )
            return

        # scan_detail: 8 AND 조건 통과
        await self._log_scan_phase(
            stock_code,
            "signal",
            detail=f"8AND 통과: {','.join(decision.matched_signals)}",
            signals=decision.matched_signals,
            price_at_event=int(current_price),
        )

        # 수량 계산
        ratio = self._entry_position_ratio()
        if self._capital_manager:
            quantity = self._capital_manager.calculate_quantity(self._strategy_type, int(current_price), ratio)
        else:
            total_asset = await self._portfolio.get_total_asset()
            if total_asset <= 0:
                return
            budget = int(total_asset * self._config.capital_allocation_pct * ratio)
            quantity = max(0, budget // int(current_price))
        if quantity <= 0:
            logger.info("scalping_momentum 가용자금 부족 — 진입 스킵", stock_code=stock_code)
            await self._log_scan_phase(
                stock_code,
                "capital_block",
                block_reason="가용자금 부족 (수량 0)",
                price_at_event=int(current_price),
            )
            return

        # 주문 실행
        stock_name = await resolve_stock_name(self._db, stock_code, self._kis_stock)
        try:
            trade = await self._execute_buy(
                stock_code,
                quantity,
                int(current_price),
                estimated_price=int(current_price),
                stock_name=stock_name,
                trade_reason="momentum_8and_entry",
            )
        except Exception:
            logger.exception("scalping_momentum 매수 실행 에러", stock_code=stock_code)
            return

        if trade.status in BUY_SUCCESS_STATUSES:
            await self._portfolio.update_after_buy(stock_code, trade.stock_name, trade.quantity, trade.price)
            if self._capital_manager:
                self._capital_manager.reserve(self._strategy_type, trade.price * trade.quantity)
            self._partial_manager.record_entry(stock_code, buy_price=float(trade.price), quantity=int(trade.quantity))
            self._entry_volume[stock_code] = last_candle.volume
            logger.info(
                "scalping_momentum 진입 체결",
                stock_code=stock_code,
                qty=trade.quantity,
                price=trade.price,
                signals=decision.matched_signals,
            )
            try:
                await self._record_entry_detail(stock_code, stock_name, current_price, decision.matched_signals)
            except Exception:
                pass
        elif trade.status == "rejected":
            logger.warning(
                "scalping_momentum 매수 거부",
                stock_code=stock_code,
                error=trade.error_message,
            )

    def _entry_position_ratio(self) -> float:
        """PM G1 + DailyRiskState 반영 진입 사이징 비율 (0~1)."""
        base = self._ps_max_ratio
        if self._daily_risk is not None:
            base *= self._daily_risk.current_size_multiplier()
        return base

    async def _resolve_prev_close(self, stock_code: str, current_price: float) -> float:
        cached = self._prev_close_cache.get(stock_code)
        if cached and cached > 0:
            return cached
        if not self._kis_stock:
            return 0.0
        try:
            pd = await self._kis_stock.get_price(stock_code)
            change_price = getattr(pd, "change_price", 0) or 0
            prev = int(current_price) - int(change_price)
            if prev > 0:
                self._prev_close_cache[stock_code] = float(prev)
                return float(prev)
        except Exception:
            return 0.0
        return 0.0

    async def _get_recent_scan_log_id(self) -> str | None:
        recent = (
            await self._db.execute(
                select(ScanLog)
                .where(
                    ScanLog.strategy_type == self._strategy_type,
                    ScanLog.trading_mode == self._trading_mode,
                )
                .order_by(ScanLog.scanned_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        return recent.id if recent else None

    async def _log_scan_phase(
        self,
        stock_code: str,
        phase: str,
        *,
        block_reason: str | None = None,
        detail: str | None = None,
        signals: list[str] | None = None,
        price_at_event: int = 0,
        context: dict | None = None,
    ) -> None:
        try:
            scan_log_id = await self._get_recent_scan_log_id()
            if not scan_log_id:
                return
            await record_scan_detail(
                self._db,
                scan_log_id=scan_log_id,
                stock_code=stock_code,
                stock_name="",
                phase=phase,
                block_reason=block_reason,
                detail=detail,
                signals=signals,
                price_at_event=price_at_event,
                context=context,
                strategy_type=self._strategy_type,
                trading_mode=self._trading_mode,
                pipeline_id=self._pipeline_ids.get(stock_code),
            )
            await self._db.commit()
        except Exception:
            pass

    async def _record_entry_detail(
        self,
        stock_code: str,
        stock_name: str,
        price: float,
        signals: list[str],
    ) -> None:
        await self._log_scan_phase(
            stock_code,
            "entry_approved",
            signals=signals,
            detail="8AND_pass",
            price_at_event=int(price),
        )

    # ── exit 판정 + 실행 ──

    async def _run_exit_tick(self) -> None:
        """(test-hook) 보유 종목 전체 exit 판정 + 실행."""
        await self._check_held_positions()

    async def _check_held_positions(self) -> None:
        if self._exit_manager is None:
            return
        holdings = await self._portfolio.get_holdings()
        for h in holdings:
            if h.strategy_type != self._strategy_type:
                continue
            if self._is_sell_pending(h.stock_code):
                continue
            current_price = await self._get_current_price(h.stock_code)
            if current_price <= 0:
                continue
            agg = self._candles.get(h.stock_code)
            await self._maybe_exit_holding(h, float(current_price), agg=agg)

    async def _get_current_price(self, stock_code: str) -> int:
        if not self._kis_stock:
            return 0
        try:
            pd = await self._kis_stock.get_price(stock_code)
            return int(getattr(pd, "current_price", 0) or 0)
        except Exception:
            return 0

    async def _maybe_exit_holding(
        self,
        holding,
        current_price: float,
        agg: FiveMinuteAggregator | None,
    ) -> None:
        """exit 판정 → 실행 → on_exit_filled 자동 호출."""
        self._partial_manager.update_price(holding.stock_code, current_price)

        signal_inputs: SignalExitInputs | None = None
        if agg is not None and agg.candle_count >= 3:
            signal_inputs = SignalExitInputs(
                recent_volumes=agg.get_volumes(),
                recent_opens=agg.get_opens(),
                recent_closes=agg.get_closes(),
                entry_volume=self._entry_volume.get(holding.stock_code, 0),
                current_price=current_price,
                vwap=agg.intraday_vwap(),
                rsi=compute_rsi(agg.get_closes(), period=14),
            )

        exit_signal = self._exit_manager.check_exit(
            holding.stock_code,
            current_price,
            float(holding.average_buy_price),
            signal_inputs=signal_inputs,
        )
        if not exit_signal:
            return
        await self._execute_exit(holding, current_price, exit_signal)

    async def _execute_exit(self, holding, current_price: float, exit_signal: ExitSignal) -> None:
        """exit_signal.sell_ratio 에 맞춰 매도 주문 → on_exit_filled 호출."""
        remaining_qty = int(holding.quantity)
        if remaining_qty <= 0:
            return
        # 원래 수량 기반 sell_ratio → 잔여 수량 기반 환산
        stage = self._partial_manager.get_stage(holding.stock_code)
        pos = self._partial_manager._positions.get(holding.stock_code)  # noqa: SLF001
        if exit_signal.sell_ratio >= 0.999:
            sell_qty = remaining_qty
        elif pos is not None and pos.original_qty > 0:
            sell_qty = max(1, int(round(pos.original_qty * exit_signal.sell_ratio)))
            sell_qty = min(sell_qty, remaining_qty)
        else:
            sell_qty = max(1, int(round(remaining_qty * exit_signal.sell_ratio)))

        stock_name = await resolve_stock_name(self._db, holding.stock_code, self._kis_stock)
        try:
            trade = await self._execute_sell(
                holding.stock_code,
                sell_qty,
                int(current_price),
                estimated_price=int(holding.average_buy_price),
                stock_name=stock_name,
                trade_reason=exit_signal.reason[:64],
            )
        except Exception:
            logger.exception("scalping_momentum 매도 실행 에러", stock_code=holding.stock_code)
            return

        if trade.status not in SELL_SUCCESS_STATUSES:
            if trade.status == "rejected":
                logger.warning(
                    "scalping_momentum 매도 거부",
                    stock_code=holding.stock_code,
                    error=trade.error_message,
                    reason=exit_signal.reason,
                )
            return

        self._mark_sell_pending(holding.stock_code)
        if self._capital_manager:
            self._capital_manager.release(self._strategy_type, trade.price * trade.quantity)

        # 전량 청산 여부 판정 (이번 체결로 잔고가 0 이 되는지)
        is_full_close = sell_qty >= remaining_qty or exit_signal.sell_ratio >= 0.999

        pnl_pct: float | None = None
        if is_full_close and holding.average_buy_price > 0:
            profit = calculate_net_profit(float(holding.average_buy_price), float(trade.price), int(trade.quantity))
            # pnl_pct 는 전량 기준 단가 수익률 (수수료/세금 반영)
            denom = float(holding.average_buy_price) * int(trade.quantity)
            pnl_pct = (profit / denom) if denom > 0 else 0.0

        logger.info(
            "scalping_momentum exit 체결",
            stock_code=holding.stock_code,
            reason=exit_signal.reason,
            qty=trade.quantity,
            price=trade.price,
            full_close=is_full_close,
            pnl_pct=pnl_pct,
            stage=stage.name,
        )
        await self.on_exit_filled(exit_signal, pnl_pct, full_close=is_full_close)

    # ── 강제 청산 ──

    async def _force_close_carryover_holdings(self) -> None:
        """엔진 시작 시 어제 이전 매수 잔여분 강제 청산.

        scalping_momentum 은 당일 EOD(15:20) 청산이 원칙. created_at.date() < today
        인 보유는 비정상 carry-over 로 간주하고 즉시 정리한다.
        """
        try:
            holdings = await self._portfolio.get_holdings()
            today = datetime.now(KST).date()
            carryover = [
                h
                for h in holdings
                if h.strategy_type == self._strategy_type
                and h.created_at
                and h.created_at.astimezone(KST).date() < today
            ]
            if not carryover:
                return
            logger.warning(
                "scalping_momentum 전일 잔여 보유 감지 — 강제 청산",
                stocks=[h.stock_code for h in carryover],
                count=len(carryover),
            )
            await self._force_close_all(reason="carryover")
        except Exception:
            logger.exception("scalping_momentum 전일 잔여 보유 강제 청산 실패")

    async def _force_close_all(self, reason: str) -> None:
        holdings = await self._portfolio.get_holdings()
        if not holdings:
            return
        logger.warning("scalping_momentum 강제 전량 청산", reason=reason, count=len(holdings))
        for h in holdings:
            if h.strategy_type != self._strategy_type:
                continue
            if self._is_sell_pending(h.stock_code):
                continue
            current_price = await self._get_current_price(h.stock_code)
            if current_price <= 0:
                current_price = int(h.average_buy_price)
            forced = ExitSignal(
                stock_code=h.stock_code,
                reason=reason,  # "eod" | "index_crash"
                sell_ratio=1.0,
                current_price=float(current_price),
                target_price=float(current_price),
            )
            try:
                await self._execute_exit(h, float(current_price), forced)
            except Exception:
                logger.exception("강제 청산 실패", stock_code=h.stock_code)

    # ── 지수 급락 ──

    async def _is_index_crashing(self) -> bool:
        """KOSPI 등락률이 index_crash_pct 이하로 떨어졌는지 (Redis 1분 캐시)."""
        if not self._kis_stock:
            return False
        try:
            cached = await self._redis.get(INDEX_CRASH_CACHE_KEY)
            if cached is None:
                kospi_pct_raw = await self._kis_stock.get_index_change_rate("0001")
                await self._redis.set(INDEX_CRASH_CACHE_KEY, str(kospi_pct_raw), ex=INDEX_CRASH_CACHE_TTL_SEC)
            else:
                kospi_pct_raw = float(cached)
            # KIS 는 퍼센트 단위 (-1.5 = -1.5%)
            return (float(kospi_pct_raw) / 100) <= self._index_crash_pct
        except Exception:
            return False

    # ── PM G1/G2 hook ──

    def current_entry_ratio(self) -> float:
        return self._entry_position_ratio()

    async def on_exit_filled(
        self,
        exit_signal: ExitSignal,
        pnl_pct: float | None,
        *,
        full_close: bool = False,
    ) -> None:
        """매도 체결 후 상태 전이 + PM G2 pnl 기록.

        - partial_tp_1/2 : stage 전이만. daily_risk 불변.
        - trailing_stop / stop_loss / time_exit / signal_exit* / eod / index_crash :
          전량 청산 경로. full_close=True 이면 partial 상태 정리 + daily_risk 기록.
        """
        stock = exit_signal.stock_code
        reason = exit_signal.reason

        if reason == "partial_tp_1":
            self._partial_manager.mark_stage1_done(stock)
            return
        if reason == "partial_tp_2":
            self._partial_manager.mark_stage2_done(stock)
            return

        # 전량 청산 경로
        self._partial_manager.mark_closed(stock)
        self._partial_manager.clear(stock)
        self._entry_volume.pop(stock, None)

        if full_close and pnl_pct is not None and self._daily_risk is not None:
            await self._daily_risk.record_trade_pnl(pnl_pct)

        # 재진입 쿨다운 등록 — trailing_stop / 이익 청산은 내부에서 제외됨
        if full_close:
            self._record_exit_for_cooldown(stock, reason, pnl_pct)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _bucket_minutes_into_5min(ordered_minutes: list) -> list[Candle5m]:
    """KIS minute_chart 결과를 5분봉으로 다운샘플링.

    입력은 과거→최신 순. 각 m 는 time(HHMM) / open_price / high_price / low_price /
    close_price / volume 속성을 가진 KIS 응답 객체.
    """
    buckets: dict[str, list] = {}
    order: list[str] = []
    for m in ordered_minutes:
        t = m.time
        try:
            hh = int(t[:2])
            mm = int(t[2:4])
        except (ValueError, TypeError):
            continue
        slot_mm = (mm // 5) * 5
        key = f"{hh:02d}{slot_mm:02d}"
        if key not in buckets:
            buckets[key] = []
            order.append(key)
        buckets[key].append(m)

    result: list[Candle5m] = []
    today = datetime.now(KST).date()
    for key in order:
        bars = buckets[key]
        if not bars:
            continue
        hh = int(key[:2])
        mm = int(key[2:4])
        opens = float(bars[0].open_price)
        closes = float(bars[-1].close_price)
        highs = max(float(b.high_price) for b in bars)
        lows = min(float(b.low_price) for b in bars)
        vols = sum(int(b.volume) for b in bars)
        ts = datetime(today.year, today.month, today.day, hh, mm, tzinfo=KST) - timedelta(days=1)
        result.append(
            Candle5m(
                timestamp=ts,
                open=opens,
                high=highs,
                low=lows,
                close=closes,
                volume=vols,
            )
        )
    return result
