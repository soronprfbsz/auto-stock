"""데이트레이딩 엔진 — 인트라데이 스윙 (ORB 돌파 + VWAP 눌림 재개)

진입 경로:
- 1차 ORB 돌파 (09:30~10:30): 09:00~09:30 첫 30분봉으로 오프닝 레인지 확정 → 돌파 진입
- 2차 VWAP 눌림 재개 (14:00~14:30): 추세 고점 형성 후 VWAP 눌림→복귀 시 진입
  - ORB range 미설정(장중 재기동 등) 시 VWAP fallback 경로로 오후 진입 가능
  - fallback은 강화 필터 적용 (min_candles, min_recent_up_candles)

청산:
- 장중 청산 (손절/빠른실패/VWAP이탈/분할익절)
- 15:00~15:05 강제 청산
"""

import asyncio
import time
from datetime import datetime, timedelta

import redis.asyncio as aioredis
import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.logging.scan_detail_logger import record_scan_detail
from app.common.logging.scan_logger import record_scan
from app.common.market.calendar import is_kr_business_day
from app.common.market.timezone import KST
from app.common.stock.resolver import resolve_stock_name
from app.domains.disclosure.models import Disclosure
from app.worker.trading.ai_advisor.config import create_ai_advisor
from app.worker.trading.core.defaults import (
    BUY_SUCCESS_STATUSES,
    DEFAULT_INITIAL_CAPITAL,
    SELL_SUCCESS_STATUSES,
    STREAM_KEY,
)
from app.worker.trading.core.engine_base import EngineBase
from app.worker.trading.executor.risk_manager import RiskManager, calculate_net_profit
from app.worker.trading.strategy._shared.candle import Candle, CandleAggregator
from app.worker.trading.strategy._shared.indicators.atr import AtrIndicator
from app.worker.trading.strategy.daytrading.entry_features import (
    compute_entry_features,
    rejected_entry_context,
)
from app.worker.trading.strategy.daytrading.exit_manager import DayTradingExitManager
from app.worker.trading.strategy.daytrading.orb_detector import OrbDetector
from app.worker.trading.strategy.daytrading.order_filter import DayTradingOrderFilter
from app.worker.trading.strategy.daytrading.regime_detector import RegimeDetector
from app.worker.trading.strategy.daytrading.scanner import DayTradingScanner
from app.worker.trading.strategy.daytrading.universe_snapshot import (
    SNAPSHOT_PHASE,
    UniverseObservation,
    build_snapshot_context,
    minutes_since_open,
)
from app.worker.trading.strategy.daytrading.vwap_pullback import VwapPullbackDetector

logger = structlog.get_logger()

CONSUMER_GROUP = "daytrading-engine"
CONSUMER_NAME = "daytrading-1"
HOLDING_CHECK_INTERVAL_SEC = 30
# 신호가 진입으로 이어지지 않아 detector 등록을 해제한 뒤, 같은 종목의 재신호를
# 억제하는 시간. 해제(release)만으로는 조건이 계속 성립하는 종목이 매 틱 재신호해
# AI 호출·품질 필터 호가조회까지 폭주한다. 30초 거부기록 cooldown 의 2배로 둔다.
SIGNAL_RETRY_COOLDOWN_SEC = 60.0
# 같은 종목·같은 사유의 차단 기록 최소 간격. 로깅 전용 — 매매 판단에는 관여하지 않는다.
BLOCK_RECORD_COOLDOWN_SEC = 30.0


class DayTradingEngine(EngineBase):
    """데이트레이딩 엔진 — ORB 중심 장중 모멘텀 매매"""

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
            default_strategy_type="daytrading",
        )
        self._cfg = strategy_config or {}

        # 설정 파싱
        screening_cfg = self._cfg.get("screening", {})
        exit_cfg = self._cfg.get("exit_rules", {})
        risk_cfg = self._cfg.get("risk", {})
        entry_cfg = self._cfg.get("entry_filters", {})
        windows = self._cfg.get("trading_windows", {})
        ai_cfg = self._cfg.get("ai", {})

        self._scanner = DayTradingScanner(screening_cfg)
        self._orb = OrbDetector(
            orb_candle_count=self._cfg.get("orb_candle_count", 5),
            orb_volume_ratio=self._cfg.get("orb_volume_ratio", 1.5),
            # OR 폭이 OR 중앙가 대비 이 비율 미만이면 가짜 돌파 회피 위해 차단
            min_or_width_pct=self._cfg.get("entry_filters", {}).get("min_or_width_pct", 0.0),
        )
        self._exit_mgr = DayTradingExitManager(exit_cfg)
        self._order_filter = DayTradingOrderFilter({**entry_cfg, **risk_cfg, **screening_cfg})
        self._risk_manager = RiskManager(risk_cfg)
        self._ai_advisor = create_ai_advisor(strategy_type="daytrading")
        self._ai_role = ai_cfg.get("role", "block_only")
        self._ai_top_n = ai_cfg.get("top_n_candidates", 5)
        self._vwap_pullback = VwapPullbackDetector(self._cfg.get("vwap_pullback", {}))
        self._regime = RegimeDetector(self._cfg.get("regime", {}))
        self._atr = AtrIndicator(period=14)

        # 시간 윈도우 파싱 (HH:MM → (hour, minute))
        self._orb_start = self._parse_time(windows.get("orb_start", "09:00"))  # OR 수집 시작
        self._orb_entry_start = self._parse_time(windows.get("orb_entry_start", "09:30"))  # 실제 진입 허용
        self._orb_end = self._parse_time(windows.get("orb_end", "10:30"))
        self._pb_start = self._parse_time(windows.get("pullback_start", "14:00"))
        self._pb_end = self._parse_time(windows.get("pullback_end", "14:30"))
        self._force_exit_start = self._parse_time(windows.get("force_exit_start", "15:00"))
        self._force_exit_end = self._parse_time(windows.get("force_exit_end", "15:05"))
        # 시간대별 진입 차단 (entry_blackout_windows). strategy-tuning.md §210: 14시 진입은 -14,933,
        # 12·13·15시는 +. blackout 동안 _run_scan 호출과 신규 진입 평가를 단락해 KIS REST 폴링·
        # 콜렉터 구독 요청까지 모두 차단한다 (보유 청산은 정상). 잘못된 페어(end ≤ start)는 무시.
        self._entry_blackouts: list[tuple[tuple[int, int], tuple[int, int]]] = []
        for w in windows.get("entry_blackout_windows", []) or []:
            try:
                start = self._parse_time(w["start"])
                end = self._parse_time(w["end"])
            except (KeyError, ValueError, TypeError):
                continue
            if self._to_minutes(*start) >= self._to_minutes(*end):
                continue
            self._entry_blackouts.append((start, end))

        self._max_holdings: int = self._cfg.get("max_holdings", 3)

        # position_sizing 기본값 (_load_config 없이 __init__에서 직접 파싱)
        ps = self._cfg.get("position_sizing", {})
        self._ps_min_ratio: float = ps.get("min_ratio", 0.30)
        self._ps_base_ratio: float = ps.get("base_ratio", 0.40)
        self._ps_max_ratio: float = ps.get("max_ratio", 0.50)
        self._daily_soft_trade_limit: int = risk_cfg.get("daily_max_trades", 8)

        # 종목별 캔들 + 상태
        self._candles: dict[str, CandleAggregator] = {}
        self._prev_acc_volume: dict[str, int] = {}

        # 일일 상태
        self._daily_trade_count: int = 0
        self._consecutive_losses: int = 0
        self._cooldown_until: float = 0.0
        self._last_scan: float = 0.0
        self._scan_interval_sec: int = 300
        self._state_date: str = ""
        self._preloaded_stocks: set[str] = set()
        self._preload_attempts: dict[str, float] = {}  # stock_code -> monotonic timestamp
        self._scan_log_id: str | None = None
        self._pipeline_ids: dict[str, str] = {}  # stock_code -> pipeline_id
        self._pipeline_reset_date: str = ""  # 당일 리셋용
        # 진입 거부 사유 30초 cooldown — 같은 종목·같은 사유 반복 기록 방지 (스캘핑과 동일 패턴)
        self._entry_reject_cache: dict[str, float] = {}
        # 신호가 진입으로 이어지지 않아 detector 등록을 해제한 종목의 재신호 억제 시각.
        # 해제만 하면 조건이 계속 성립하는 종목이 매 틱 재신호해 AI 호출까지 폭주한다.
        self._signal_retry_cooldown: dict[str, float] = {}
        # Stage 0 계측: 유니버스 스냅샷을 남긴 종목 (종목-일 1회, 첫 관측 시점 기록).
        # 매 스캔 기록하면 30초~5분 주기가 표본을 수십 배 부풀려 게이트 중요도를
        # 왜곡한다(2026-07-30 틱 200배 부풀림 교훈).
        self._snapshot_codes: set[str] = set()

    def _block_record_allowed(self, stock_code: str, reason: str) -> bool:
        """같은 종목·같은 사유의 차단 기록을 30초에 1회로 제한한다.

        쿨다운이 없으면 차단이 지속되는 동안 구독 중 모든 종목의 모든 틱이 쌓여
        게이트 중요도 판정이 최대 200배 왜곡된다(2026-07-31 실측: risk_block
        13,213행 = 실제 6종목). 사유는 괄호 앞 카테고리만 키로 쓴다 — 가격 등
        동적 값이 매번 달라지면 쿨다운이 무력화된다.
        """
        key = f"{stock_code}:{reason.split('(', 1)[0]}"
        now_sec = time.monotonic()
        if now_sec - self._entry_reject_cache.get(key, 0.0) < BLOCK_RECORD_COOLDOWN_SEC:
            return False
        self._entry_reject_cache[key] = now_sec
        return True

    def _release_signal_trigger(self, stock_code: str, *, is_orb: bool) -> None:
        """신호가 진입으로 이어지지 않았을 때 detector 의 '당일 1회' 소진을 되돌린다.

        detector 는 신호 반환 시점에 `_triggered` 를 등록하므로, 이후 fallback
        강화필터·AI 차단·품질 필터·가용자금 부족·주문 실패로 막히면 진입 없이
        당일 기회가 타버렸다(2026-07-30: vwap 83 종목-일 중 진입 3건).
        해제와 함께 재신호 쿨다운을 걸어 같은 조건이 매 틱 재신호하는 것을 막는다.
        """
        if is_orb:
            self._orb.release(stock_code)
        else:
            self._vwap_pullback.release(stock_code)
        self._signal_retry_cooldown[stock_code] = time.monotonic() + SIGNAL_RETRY_COOLDOWN_SEC

    async def _get_or_create_pipeline_id(self, stock_code: str) -> str:
        """종목별 당일 단일 pipeline_id를 유지해 반복 candidate가 40개 파이프라인으로 쪼개지는 문제 해결.

        순서: in-memory → Redis → 새로 생성. TTL은 당일 장마감(15:30)까지.
        daily reset 시 in-memory clear, Redis TTL 자연 만료.
        """
        from uuid import uuid4

        today = datetime.now(KST).strftime("%Y-%m-%d")
        if today != self._pipeline_reset_date:
            self._pipeline_ids.clear()
            self._pipeline_reset_date = today

        if stock_code in self._pipeline_ids:
            return self._pipeline_ids[stock_code]

        redis_key = f"pipeline:daytrading:{stock_code}"
        if self._redis is not None:
            try:
                existing = await self._redis.get(redis_key)
                if existing:
                    pid = existing.decode() if isinstance(existing, bytes) else str(existing)
                    self._pipeline_ids[stock_code] = pid
                    return pid
            except Exception:
                pass

        pid = str(uuid4())
        self._pipeline_ids[stock_code] = pid
        if self._redis is not None:
            try:
                now_kst = datetime.now(KST)
                eod = now_kst.replace(hour=15, minute=30, second=0, microsecond=0)
                if eod <= now_kst:
                    eod = eod + timedelta(hours=17, minutes=30)
                ttl_sec = max(60, int((eod - now_kst).total_seconds()))
                await self._redis.set(redis_key, pid, ex=ttl_sec)
            except Exception:
                pass
        return pid

    async def _load_config(self) -> None:
        # daytrading 은 __init__ 에서 이미 전체 설정을 파싱한다.
        pass

    @staticmethod
    def _parse_time(s: str) -> tuple[int, int]:
        parts = s.split(":")
        return int(parts[0]), int(parts[1])

    def _to_minutes(self, h: int, m: int) -> int:
        return h * 60 + m

    def _maybe_reset_daily(self, now: datetime) -> None:
        today = now.strftime("%Y-%m-%d")
        if self._state_date != today:
            self._state_date = today
            self._daily_trade_count = 0
            self._consecutive_losses = 0
            self._cooldown_until = 0.0
            self._preloaded_stocks.clear()
            self._preload_attempts.clear()
            self._signal_retry_cooldown.clear()
            self._snapshot_codes.clear()
            self._orb.reset_daily()
            self._exit_mgr.reset_daily()
            self._order_filter.reset_daily()
            self._vwap_pullback.reset_daily()
            self._regime.reset_daily()
            for agg in self._candles.values():
                agg.reset_intraday()
            logger.info("데이트레이딩 일일 상태 초기화", date=today, strategy="daytrading")

    def _in_window(self, now_min: int, start: tuple[int, int], end: tuple[int, int]) -> bool:
        return self._to_minutes(*start) <= now_min < self._to_minutes(*end)

    def _is_entry_blackout(self, now_min: int) -> bool:
        """현재 시각이 entry_blackout_windows 중 하나에 속하는지.

        True 면 _run_scan 과 _process_tick 의 신규 진입 평가가 모두 단락된다. 보유 청산은 영향 없음.
        """
        return any(self._in_window(now_min, s, e) for s, e in self._entry_blackouts)

    def _in_scan_window(self, now_min: int) -> bool:
        """후보 스캔(KIS REST 폴링·콜렉터 구독) 허용 구간.

        09:00(OR 관찰)부터 진입창 끝(pullback_end)까지. 그 이후엔 진입이 불가하므로
        스캔도 멈춘다 — 안 그러면 "진입 윈도우 외" 후보만 기록하는 순수 낭비가 된다.
        상한을 리터럴로 두지 말고 pullback_end에 묶어 config 변경에 자동 정렬한다.
        entry_blackout 구간도 진입을 안 하므로 동일하게 제외. 보유 청산은 스캔과 무관.
        """
        return self._to_minutes(9, 0) <= now_min < self._to_minutes(*self._pb_end) and not self._is_entry_blackout(
            now_min
        )

    async def _force_close_carryover_holdings(self, now: datetime) -> None:
        """엔진 시작 시 어제 이전 매수 잔여분(intraday 규칙 위반) 강제 시장가 청산.

        daytrading 은 당일 EOD 청산이 원칙이므로 created_at.date() < today 인 보유는
        비정상 carry-over 로 간주하고 즉시 정리한다. 장 외 시각이면 `_force_exit_all`
        내부 로직이 '장종료' 거절을 받고 다음 거래 시점에 재시도한다.
        """
        try:
            holdings = await self._portfolio.get_holdings()
            today = now.date()
            carryover = [h for h in holdings if h.created_at and h.created_at.astimezone(KST).date() < today]
            if not carryover:
                return
            logger.warning(
                "데이트레이딩 전일 잔여 보유 감지 — 강제 청산 시도",
                stocks=[h.stock_code for h in carryover],
                count=len(carryover),
                strategy="daytrading",
            )
            await self._force_exit_all()
        except Exception as e:
            logger.error("전일 잔여 보유 강제 청산 실패", error=str(e), strategy="daytrading")

    async def _restore_holding_stocks_orb(self, now: datetime) -> None:
        """장중 재시작 시 보유 종목의 ORB를 즉시 복원 + 구독 요청."""
        if now.hour < 9:
            return

        try:
            holdings = await self._portfolio.get_holdings()
            if not holdings:
                return

            holding_codes = [h.stock_code for h in holdings]
            logger.info(
                "장중 재시작 — 보유 종목 ORB 복원 시작",
                stocks=len(holding_codes),
                strategy="daytrading",
            )

            # ORB 복원
            for stock_code in holding_codes:
                await self._maybe_preload_intraday_state(stock_code, now)

            # 개선: 보유 종목 강제 구독 요청 (Pub/Sub 메시지 손실 대비)
            from app.worker.trading.core.defaults import SUBSCRIBE_REQUEST_CHANNEL

            try:
                import json

                # 1차: 강제 플래그와 함께 발행
                await self._redis.publish(
                    SUBSCRIBE_REQUEST_CHANNEL,
                    json.dumps(
                        {
                            "codes": holding_codes,
                            "source": "daytrading",
                            "force": True,
                        }
                    ),
                )
                logger.info(
                    "시작 시 보유 종목 구독 요청",
                    codes=holding_codes,
                    strategy="daytrading",
                )

                # 2차: 50ms 후 재발행 (콜렉터 미처리 대비)
                await asyncio.sleep(0.05)
                await self._redis.publish(
                    SUBSCRIBE_REQUEST_CHANNEL,
                    json.dumps(
                        {
                            "codes": holding_codes,
                            "source": "daytrading",
                            "force": True,
                            "retry": True,
                        }
                    ),
                )
            except Exception as e:
                logger.warning("보유 종목 구독 요청 실패", error=str(e), strategy="daytrading")

        except Exception as e:
            logger.warning("보유 종목 ORB 복원 실패 (무시)", error=str(e), strategy="daytrading")

    async def start(self) -> None:
        """엔진 시작"""
        self._is_running = True
        logger.info("엔진 시작", strategy_type=self._strategy_type, label="데이트레이딩")

        await self._init_kis()

        # 개선: 장중 재시작 시 보유 종목의 ORB 즉시 복원
        from app.common.market.timezone import now_kst

        now = now_kst()
        # 전일 이전 매수 잔여분(intraday carry-over) 우선 청산 — ORB 복원 전에 실행
        await self._force_close_carryover_holdings(now)
        if now.hour >= 9:
            await self._restore_holding_stocks_orb(now)

        try:
            await self._redis.xgroup_create(STREAM_KEY, CONSUMER_GROUP, id="0", mkstream=True)
        except Exception:
            pass

        _last_holding_check: float = 0.0

        while self._is_running:
            try:
                now = datetime.now(KST)
                self._maybe_reset_daily(now)
                now_min = now.hour * 60 + now.minute

                if not is_kr_business_day(now):
                    await asyncio.sleep(300)
                    continue

                # 강제 청산 — 15:00(force_exit_start) 부터 15:30(장 마감) 직전까지
                # 매 cycle 시도. _force_exit_all 은 sell_pending 종목 skip 하므로
                # 중복 매도 위험 없음. KIS rate limit 등으로 한 cycle 실패해도
                # 다음 cycle 재시도 → race condition 회피.
                force_exit_start_min = self._to_minutes(*self._force_exit_start)
                if force_exit_start_min <= now_min < self._to_minutes(15, 30):
                    await self._force_exit_all()

                # 장 외 시간 대기 → 다음 활성 시간까지 sleep (force_exit 종료 후)
                if now_min < self._to_minutes(9, 0) or now_min >= self._to_minutes(15, 30):
                    from app.common.market.hours import seconds_until_kst

                    wait = seconds_until_kst(9, 0)
                    logger.info("장외 시간, 다음 장까지 대기", strategy="daytrading", wait_minutes=round(wait / 60))
                    await asyncio.sleep(wait)
                    continue

                # 보유 종목 주기 청산 체크 (30초)
                now_mono = time.monotonic()
                if now_mono - _last_holding_check >= HOLDING_CHECK_INTERVAL_SEC:
                    _last_holding_check = now_mono
                    await self._check_held_positions(now)

                # 종목 스캔 (5분 간격). 허용 구간은 _in_scan_window 참조.
                if now_mono - self._last_scan >= self._scan_interval_sec and self._in_scan_window(now_min):
                    self._last_scan = now_mono
                    await self._run_scan()

                # Redis Stream 틱 수신
                messages = await self._redis.xreadgroup(
                    CONSUMER_GROUP,
                    CONSUMER_NAME,
                    {STREAM_KEY: ">"},
                    count=10,
                    block=1000,
                )
                for stream, entries in messages:
                    for msg_id, data in entries:
                        await self._process_tick(data, now)
                        await self._redis.xack(STREAM_KEY, CONSUMER_GROUP, msg_id)

            except asyncio.CancelledError:
                break
            except Exception as e:
                import traceback as _tb

                logger.error(
                    "데이트레이딩 엔진 오류",
                    error=str(e),
                    traceback=_tb.format_exc(),
                    strategy="daytrading",
                )
                await asyncio.sleep(1)

        logger.info("엔진 종료", strategy_type=self._strategy_type)

    # ─── 스캔 ─────────────────────────────────────────────

    async def _run_scan(self) -> None:
        """스크리너 실행 → 레짐(시장 폭락) 갱신 → scan_log 기록."""
        held_codes = {h.stock_code for h in await self._portfolio.get_holdings()}
        blocked = set(self._order_filter._loss_times.keys())
        # Stage 0 계측 — 게이트 통과 여부와 무관하게 평가한 전 종목을 수집한다.
        universe_obs: list[UniverseObservation] = []
        candidates, rejection_counts, total_checked = await self._scanner.scan(
            self._kis_stock, held_codes, blocked, universe_sink=universe_obs
        )

        # 지수는 스캔당 1회만 조회해 레짐 판정과 Stage 0 스냅샷이 같은 값을 공유한다.
        # 예전엔 detector 가 주식 TR 로 따로 조회해 항상 0.0 을 받았다(= 게이트 사망).
        index_change_rate = await self._kospi_change_rate()
        await self._regime.update(index_change_rate, len(candidates))

        # 매 스캔 1줄 기록 — "발동한 적 없는 게이트"와 "죽은 게이트"를 구분하는 유일한
        # 수단이다. 이번 버그가 3,524 스캔 동안 들키지 않은 이유가 정확히 이 침묵이었다.
        if index_change_rate is None:
            logger.warning("레짐 지수 조회 실패 — 차단 판단 불가(통과 처리)", strategy="daytrading")
        else:
            logger.info(
                "레짐 지수",
                kospi=f"{index_change_rate:+.2%}",
                blocked=self._regime.is_blocked,
                strategy="daytrading",
            )

        # scan_log 생성
        is_regime_blocked = self._regime.is_blocked
        status = "regime_blocked" if is_regime_blocked else "success"
        # 필터별 거부 분해 — 후보 0건일 때 어느 필터가 막았는지 진단용
        rej = rejection_counts
        rej_breakdown = (
            f" (거부: 등락률 {rej['change_rate']}, 거래량비 {rej['volume_ratio']}, "
            f"거래대금 {rej['trading_value']}, 스프레드 {rej['spread']}, "
            f"파생ETF {rej.get('derivative_etf', 0)}"
            # 거부가 아니라 "전일거래량 미제공으로 RVOL 판정 불가 → 통과"시킨 건수.
            f" | 거래량판정불가 {rej.get('volume_unverified', 0)})"
        )
        # 지수는 차단 여부와 무관하게 항상 남긴다 — 사후 반사실(이 문턱이었다면?)의 라벨이다.
        kospi_note = f" | KOSPI {index_change_rate:+.2%}" if index_change_rate is not None else " | KOSPI 조회실패"
        blocked_note = " (시장 폭락 진입 차단)" if is_regime_blocked else ""
        msg = f"{total_checked}종목 스캔 → {len(candidates)}건 후보{rej_breakdown}{kospi_note}{blocked_note}"
        scan_log = await record_scan(
            self._db,
            "daytrading",
            total_checked=total_checked,
            candidates_found=len(candidates),
            # 차단됐다고 0 으로 덮지 않는다 — 스크리닝은 실제로 통과했고, 덮으면
            # 퍼널 지표에 가짜 "후보 0"이 섞여 튜닝 분석을 오염시킨다. 차단 사실은 status 로.
            candidates_passed=len(candidates),
            filter_passed=len(candidates),
            status=status,
            message=msg,
            trading_mode=self._trading_mode,
        )
        if scan_log is None:
            return  # 기록 실패 — scan_detail 도 스킵
        self._scan_log_id = scan_log.id

        # scan_detail에 후보 기록 — 현재 엔진 상태를 detail에 포함
        now_kst = datetime.now(KST)
        now_min = now_kst.hour * 60 + now_kst.minute
        in_orb = self._in_window(now_min, self._orb_start, self._orb_end)
        in_pb = self._in_window(now_min, self._pb_start, self._pb_end)

        for c in candidates:
            # 같은 종목 반복 candidate는 하나의 pipeline으로 묶어 UI에서 "하루 종일 대기" 맥락 유지
            pipe_id = await self._get_or_create_pipeline_id(c.stock_code)
            # 후보가 왜 다음 단계로 안 가는지 상태 설명
            if is_regime_blocked:
                phase = "regime_blocked"
                block_reason = "시장 폭락 감지로 신규 진입 차단"
                status_note = ""
            else:
                phase = "candidate"
                block_reason = None
                notes = []
                if not in_orb and not in_pb:
                    notes.append(f"진입 윈도우 외 (현재 {now_kst.strftime('%H:%M')})")
                elif in_orb:
                    if not self._orb.has_range(c.stock_code):
                        notes.append("ORB 범위 수집 대기 중")
                    else:
                        notes.append("ORB 돌파 대기 중")
                elif in_pb:
                    notes.append("VWAP 눌림 재개 대기 중")
                status_note = " | ".join(notes) if notes else "진입 조건 평가 대기"

            # volume_ratio None = 두 KIS 소스 모두 전일 거래량 미제공 → RVOL 판정 불가
            vr_text = f"{c.volume_ratio:.1f}배" if c.volume_ratio is not None else "판정불가"
            base_detail = f"등락률={c.change_rate:+.1%} 거래량={vr_text}"
            detail = f"{base_detail} | {status_note}" if not is_regime_blocked else base_detail

            await record_scan_detail(
                self._db,
                scan_log_id=scan_log.id,
                stock_code=c.stock_code,
                stock_name=c.stock_name,
                phase=phase,
                block_reason=block_reason,
                score=None,
                detail=detail,
                price_at_event=c.current_price,
                context={
                    "change_rate": c.change_rate,
                    "volume_ratio": c.volume_ratio,
                    "universe": c.universe,
                },
                strategy_type="daytrading",
                trading_mode=self._trading_mode,
                pipeline_id=pipe_id,
            )
        await self._db.commit()

        if candidates:
            codes = [c.stock_code for c in candidates[:10]]
            logger.info("데이트레이딩 스캔 후보", count=len(candidates), strategy="daytrading", top=codes[:5])

            # 콜렉터에 구독 요청 — 콜렉터가 WebSocket에 추가 구독하여 틱 발행
            from app.worker.trading.core.defaults import SUBSCRIBE_REQUEST_CHANNEL

            try:
                import json

                # 개선: 재시도 로직 추가 (1회 기본 + 100ms 후 재발행)
                for attempt in range(2):
                    try:
                        await self._redis.publish(
                            SUBSCRIBE_REQUEST_CHANNEL,
                            json.dumps(
                                {
                                    "codes": codes,
                                    "source": "daytrading",
                                    "attempt": attempt + 1,
                                }
                            ),
                        )
                        if attempt == 0:
                            logger.info(
                                "콜렉터 구독 요청 전송",
                                codes=codes[:5],
                                strategy="daytrading",
                            )
                            await asyncio.sleep(0.1)
                        break
                    except Exception as e:
                        if attempt == 0:
                            logger.debug(
                                "콜렉터 구독 요청 재시도",
                                error=str(e),
                                strategy="daytrading",
                            )
                        else:
                            logger.warning(
                                "콜렉터 구독 요청 실패",
                                codes=codes[:5],
                                error=str(e),
                                strategy="daytrading",
                            )
            except Exception as e:
                logger.warning("콜렉터 구독 요청 실패", error=str(e), strategy="daytrading")

        # Stage 0 계측은 **매매 경로가 전부 끝난 뒤** 마지막에 한다. 콜렉터 구독 publish
        # 앞에 두면 계측 실패가 그 사이클의 구독을 통째로 날려 틱·진입이 사라진다.
        # 예외를 삼키되 rollback 은 반드시 한다 — 이 세션은 포트폴리오와 공유하므로
        # abort 상태로 남기면 다음 사이클의 매수/매도 DB 쓰기까지 전부 실패한다.
        try:
            await self._record_universe_snapshot(scan_log.id, universe_obs, now_kst, index_change_rate)
        except Exception as e:
            logger.warning("유니버스 스냅샷 기록 실패", error=f"{type(e).__name__}: {e}", strategy="daytrading")
            try:
                await self._db.rollback()
            except Exception:
                pass

    async def _record_universe_snapshot(
        self,
        scan_log_id: str,
        observations: list[UniverseObservation],
        now: datetime,
        kospi_change_rate: float | None,
    ) -> None:
        """스캔 유니버스 전 종목을 종목-일 1회 기록한다 (Stage 0 계측 전용).

        후보(candidate)만 남기면 '이미 게이트를 통과한 것들끼리'만 비교하게 돼
        횡단면 랭킹을 검증할 수 없다. 거부된 종목까지 같은 스키마로 남겨야
        "무엇을 샀어야 했나"를 사후에 물을 수 있다 — 2026-07-31 실측에서 후보 풀
        안에는 매 거래일 오르는 종목이 있었고(61/61일), 없는 건 고르는 축이었다.

        `pipeline_id` 를 붙이지 않으므로 UI 후보 목록(pipeline 기준 조회)에는
        나타나지 않는다. 매매 판단에도 일절 쓰이지 않는다.
        """
        fresh = [o for o in observations if o.stock_code not in self._snapshot_codes]
        if not fresh:
            return

        disclosures = await self._recent_disclosures({o.stock_code for o in fresh}, now)
        snapshot_min = minutes_since_open(now)
        for o in fresh:
            # 같은 스캔 응답 안의 중복 종목까지 막는다 — `fresh` 는 루프 전에 한 번
            # 계산되므로 순위 API 가 같은 코드를 두 번 주면 둘 다 통과한다.
            if o.stock_code in self._snapshot_codes:
                continue
            rcept_dt, event_type = disclosures.get(o.stock_code, (None, None))
            await record_scan_detail(
                self._db,
                scan_log_id=scan_log_id,
                stock_code=o.stock_code,
                stock_name=o.stock_name,
                phase=SNAPSHOT_PHASE,
                detail=f"{o.universe} #{o.universe_rank} · {o.gate}",
                price_at_event=o.current_price,
                context=build_snapshot_context(
                    o,
                    snapshot_min=snapshot_min,
                    kospi_change_rate=kospi_change_rate,
                    disclosure_rcept_dt=rcept_dt,
                    disclosure_event_type=event_type,
                    disclosure_source="dart" if rcept_dt else None,
                ),
                strategy_type="daytrading",
                trading_mode=self._trading_mode,
            )
            self._snapshot_codes.add(o.stock_code)
        await self._db.commit()

    async def _kospi_change_rate(self) -> float | None:
        """KOSPI 등락률(비율). 조회 불가면 None. **스캔당 1회** 호출해 공유한다.

        업종 TR(`FHPUP02100000`)을 쓴다. 예전에 `RegimeDetector` 가 쓰던
        `get_price("0001")` 은 **주식** TR(`fid_cond_mrkt_div_code="J"`)이라 지수 코드에
        대해 에러 없이 빈 응답을 줘서 등락률이 항상 0.0 이었고, 그래서 폭락 차단이
        3,524 스캔 동안 한 번도 발동하지 못했다(2026-07-31 발견).

        이 값 하나를 레짐 판정과 Stage 0 스냅샷이 함께 쓴다 — 같은 시장 사실을 두 코드가
        서로 다른 API 로 각자 구하던 구조가 이번 버그의 원인이었다.

        **비용: 스캔당 KIS 1회**(일 ~48회). `IndexSessionProvider` 는 KOSPI+KOSDAQ 2건을
        5분 TTL 로 캐시하는데 스캔 주기가 정확히 300초라 매번 캐시 미스가 나 오히려 2회가
        된다 — 여기선 KOSDAQ 이 필요 없으므로 단건이 싸다.
        실패는 삼키고 None 을 남긴다(계측·판정이 스캔을 막지 않는다 = fail-open).
        """
        if self._kis_stock is None:
            return None
        try:
            return float(await self._kis_stock.get_index_change_rate("0001")) / 100
        except Exception as e:
            logger.debug("스냅샷 지수 조회 실패", error=str(e), strategy="daytrading")
            return None

    async def _recent_disclosures(self, codes: set[str], now: datetime) -> dict[str, tuple[str, str | None]]:
        """최근 공시 (stock_code -> (rcept_dt, event_type)).

        가격 밖 정보원을 처음부터 스냅샷에 실어야 "가격 피처는 죽고 이벤트 피처만
        산다"는 가설을 같은 IC 루프에서 동시 검정할 수 있다. 창을 5일로 잡은 것은
        월요일에 `range(3)` 이 월·일·토가 돼 **직전 영업일인 금요일을 놓치기** 때문이고,
        실제 시차는 `disclosure_rcept_dt` 로 분석에서 되살릴 수 있다.

        **14자리 접수번호만 센다.** `disclosure` 테이블에는 타 전략 스캐너가 남긴
        마커(`breakout_251340_20260729` 형태)가 섞여 있어(전기간 2,472행 중 203행),
        그걸 세면 `has_disclosure` 가 "다른 가격기반 스크리너도 이 종목을 골랐다"는
        뜻이 된다 — 검정하려는 '가격 밖 정보'의 정반대다.

        trading_mode 는 걸지 않는다 — 공시는 시장 사실이라 모드와 무관하고,
        한쪽 모드에서만 수집된 경우 결측이 되기 때문.
        """
        if not codes:
            return {}
        window = [(now - timedelta(days=d)).strftime("%Y%m%d") for d in range(5)]
        try:
            rows = (
                await self._db.execute(
                    select(Disclosure.stock_code, Disclosure.rcept_dt, Disclosure.event_type)
                    .where(
                        Disclosure.stock_code.in_(codes),
                        Disclosure.rcept_dt.in_(window),
                        func.length(Disclosure.rcept_no) == 14,
                    )
                    .order_by(Disclosure.rcept_dt.desc())
                )
            ).all()
        except Exception as e:
            # 이 세션은 포트폴리오·주문 기록과 공유한다. rollback 없이 삼키면 세션이
            # abort 상태로 남아 이후 매수/매도 DB 쓰기가 재시작 전까지 전부 실패한다
            # (공시 조회 실패 → 세션 롤백 → 사이클 전체 실패 전례와 같은 형태).
            logger.warning("유니버스 스냅샷 공시 조회 실패", error=str(e), strategy="daytrading")
            try:
                await self._db.rollback()
            except Exception:
                pass
            return {}
        latest: dict[str, tuple[str, str | None]] = {}
        for stock_code, rcept_dt, event_type in rows:
            latest.setdefault(stock_code, (rcept_dt, event_type))
        return latest

    async def _maybe_preload_intraday_state(self, stock_code: str, now: datetime) -> None:
        """장중 재기동 시 ORB/VWAP 계산을 위해 당일 1분봉을 복원한다."""
        if not self._kis_stock or stock_code in self._preloaded_stocks:
            return
        if now.hour < 9:
            return

        orb_count = self._cfg.get("orb_candle_count", 5)
        # ORB 형성 구간(09:00 ~ 09:{orb_count}) 내에서는 캔들이 물리적으로 부족해
        # KIS API 를 호출해도 항상 실패 → 호출 자체를 스킵. orb_count 분 경과 후 재시도.
        orb_end_min = 9 * 60 + orb_count
        cur_min = now.hour * 60 + now.minute
        if cur_min < orb_end_min:
            return

        # 재시도 쿨다운: 마지막 시도 후 최소 60초 경과한 경우에만 재시도
        last_attempt = self._preload_attempts.get(stock_code, 0.0)
        if last_attempt and time.monotonic() - last_attempt < 60:
            return
        self._preload_attempts[stock_code] = time.monotonic()

        # 개선: 재시도 로직 추가 (최대 3회, 1초 간격)
        minutes = None
        for attempt in range(3):
            try:
                minutes = await self._kis_stock.get_today_full_minutes(stock_code)
                if minutes:
                    break
                if attempt < 2:
                    await asyncio.sleep(1)
            except Exception as e:
                if attempt < 2:
                    logger.debug(
                        "데이트레이딩 분봉 백필 재시도",
                        stock_code=stock_code,
                        attempt=attempt + 1,
                        error=str(e),
                        strategy="daytrading",
                    )
                    await asyncio.sleep(1)
                else:
                    logger.warning(
                        "데이트레이딩 분봉 백필 실패",
                        stock_code=stock_code,
                        attempts=3,
                        error=str(e),
                        strategy="daytrading",
                    )
                    return

        if not minutes:
            logger.warning(
                "데이트레이딩 ORB 복원 실패 — 분봉 데이터 없음",
                stock_code=stock_code,
                strategy="daytrading",
            )
            return

        candles: list[Candle] = []
        opening_candles: list[Candle] = []
        current_hhmm = now.strftime("%H%M")

        for item in minutes:
            if not item.time or item.time < "090000" or item.time[:4] > current_hhmm:
                continue
            ts = datetime(
                now.year,
                now.month,
                now.day,
                int(item.time[:2]),
                int(item.time[2:4]),
                tzinfo=KST,
            )
            candle = Candle(
                timestamp=ts,
                open=float(item.open_price),
                high=float(item.high_price),
                low=float(item.low_price),
                close=float(item.close_price),
                volume=int(item.volume),
            )
            candles.append(candle)
            orb_end = f"09{orb_count:02d}00"  # orb_count=5 → "090500"
            if item.time <= orb_end:
                opening_candles.append(candle)

        if not candles:
            logger.warning(
                "데이트레이딩 ORB 복원 실패 — 유효한 캔들 없음",
                stock_code=stock_code,
                strategy="daytrading",
            )
            return

        agg = self._candles.setdefault(stock_code, CandleAggregator(max_candles=200))
        agg.reset_intraday()
        agg.preload(candles)

        if len(opening_candles) >= orb_count and self._orb.try_set_range(stock_code, opening_candles[:orb_count]):
            self._preloaded_stocks.add(stock_code)  # 성공 시에만 완료 처리
            logger.info(
                "데이트레이딩 ORB/VWAP 복원",
                stock_code=stock_code,
                candles=len(candles),
                opening_candles=len(opening_candles),
                strategy="daytrading",
            )
        else:
            logger.warning(
                "데이트레이딩 ORB 복원 실패 — 개장 캔들 부족",
                stock_code=stock_code,
                opening_candles=len(opening_candles),
                required=orb_count,
                strategy="daytrading",
            )

    # ─── 틱 처리 ──────────────────────────────────────────

    async def _process_tick(self, data: dict, now: datetime) -> None:
        stock_code = data.get("stock_code", "")
        if not stock_code:
            return

        current_price = int(data.get("current_price", 0))
        acc_volume = int(data.get("accumulated_volume", 0))
        if current_price <= 0:
            return

        # 구간 거래량 계산
        prev_acc = self._prev_acc_volume.get(stock_code, 0)
        volume = max(0, acc_volume - prev_acc) if prev_acc > 0 else 0
        self._prev_acc_volume[stock_code] = acc_volume

        # 캔들 집계
        if stock_code not in self._candles:
            self._candles[stock_code] = CandleAggregator(max_candles=200)
        agg = self._candles[stock_code]
        agg.update(current_price, volume)

        now_min = now.hour * 60 + now.minute

        if not self._orb.has_range(stock_code):
            await self._maybe_preload_intraday_state(stock_code, now)
            agg = self._candles[stock_code]

        # ── 1. 보유 종목 청산 체크 ──
        if self._is_sell_pending(stock_code):
            return
        holdings = await self._portfolio.get_holdings()
        for h in holdings:
            if h.stock_code == stock_code:
                vwap = agg.get_intraday_vwap() if agg else 0
                # get_lows()는 최신순 — 최근 3봉 저가는 앞에서 자른다.
                candle_lows = list(agg.get_lows())[:3] if agg else []
                self._exit_mgr.update_candle_low(stock_code, candle_lows)

                # ATR 계산
                closes = list(agg.get_closes()) if agg else []
                atr_val = 0.0
                if len(closes) >= 15:
                    atr_result = self._atr.calculate(closes)
                    atr_val = atr_result.get("atr", 0.0)

                exit_signal = self._exit_mgr.check_exit(
                    stock_code,
                    current_price,
                    float(h.average_buy_price),
                    vwap,
                    atr=atr_val,
                )
                if exit_signal:
                    await self._execute_exit(h, current_price, exit_signal)
                return  # 보유 종목은 신규 진입 평가 안 함

        # ── 2. 신규 진입 조건 ──

        # 본 전략 스크리닝을 통과한 당일 후보만 진입 평가한다. 콜렉터는 다른 전략의 후보와
        # `_restore_holding_stocks_orb` 가 요청한 전략 무관 보유 종목까지 함께 구독하므로,
        # 가드가 없으면 daytrading 스캔(max_change_rate 등)을 한 번도 거치지 않은 종목이
        # ORB/VWAP 신호만으로 진입한다. `_pipeline_ids` 는 `_run_scan` 의 후보 루프에서만
        # 채워지므로 "당일 스크리닝 1회 이상 통과" 와 동치다.
        # 2026-07-31 092190: 당일 스캔 후보에 한 번도 없었으나 pullback 전략의 잔여 보유분이라
        # ORB 복원 대상이 됐고, 전일 종가 대비 +11.4% 인 당일 최고가에 매수 → 손절.
        if stock_code not in self._pipeline_ids:
            return

        # entry_blackout 시간대(예: 14:00~15:00)에는 신규 진입 평가 전부 단락 — preload·ORB
        # 돌파·VWAP 풀백 등 KIS API/DB 사이드이펙트 차단. 보유 청산은 위에서 이미 처리됨.
        if self._is_entry_blackout(now_min):
            return

        # 시간 윈도우: OR 수집 09:00~10:30, 진입은 09:30(orb_entry_start) 이후만 허용
        in_orb_window = self._in_window(now_min, self._orb_start, self._orb_end)  # OR 수집 포함
        in_orb_entry = in_orb_window and now_min >= self._to_minutes(*self._orb_entry_start)
        in_pb_window = self._in_window(now_min, self._pb_start, self._pb_end)
        if not in_orb_window and not in_pb_window:
            return

        # 시장 폭락이면 신규 진입 제한 (청산은 위에서 이미 처리됨 — 차단해도 포지션 방치 없음)
        if self._regime.is_blocked:
            return

        # 쿨다운 체크
        if time.monotonic() < self._cooldown_until:
            return

        # 소프트 거래 한도
        if self._daily_trade_count >= self._daily_soft_trade_limit:
            return

        # scan_detail 기록은 본 전략의 candidate(=pipeline_id 보유) 종목에 한정.
        # collector 가 다른 전략(scalping 등) 후보까지 구독해 그 틱이 함께 들어오는데,
        # 가드가 없으면 본 scan_log 의 candidates_passed=N 과 scan_detail 종목 수가
        # 어긋나 UI 카운트 불일치를 만든다 (스캘핑 tick_entry 패턴과 정합).
        pipe_id = self._pipeline_ids.get(stock_code)

        # 동시 보유 한도
        if len(holdings) >= self._max_holdings:
            reason = f"동시 보유 한도 초과 ({len(holdings)}/{self._max_holdings})"
            if self._scan_log_id and pipe_id and self._block_record_allowed(stock_code, reason):
                await record_scan_detail(
                    self._db,
                    scan_log_id=self._scan_log_id,
                    stock_code=stock_code,
                    stock_name="",
                    phase="risk_block",
                    block_reason=reason,
                    price_at_event=current_price,
                    strategy_type="daytrading",
                    trading_mode=self._trading_mode,
                    pipeline_id=pipe_id,
                )
            return

        # 일일 손실 한도
        total_asset = await self._portfolio.get_total_asset()
        if self._capital_manager:
            risk_total_asset = self._capital_manager.get_allocated_capital(self._strategy_type)
        else:
            risk_total_asset = total_asset
        can_trade, risk_reason = self._risk_manager.check_can_trade(stock_code, 0, risk_total_asset, len(holdings))
        if not can_trade:
            reason = risk_reason or "리스크 한도 초과"
            if self._scan_log_id and pipe_id and self._block_record_allowed(stock_code, reason):
                await record_scan_detail(
                    self._db,
                    scan_log_id=self._scan_log_id,
                    stock_code=stock_code,
                    stock_name="",
                    phase="risk_block",
                    block_reason=reason,
                    price_at_event=current_price,
                    strategy_type="daytrading",
                    trading_mode=self._trading_mode,
                    pipeline_id=pipe_id,
                )
            return

        # OR 수집 (09:00~09:30: 첫 30개 1분봉으로 오프닝 레인지 확정)
        # 진입 판정 전 구간은 과거→최신 오름차순 캔들을 쓴다 — candles[-1]=직전 완성봉.
        candles = agg.get_candles_oldest_first() if agg else []
        if not self._orb.has_range(stock_code) and len(candles) >= self._cfg.get("orb_candle_count", 30):
            self._orb.try_set_range(stock_code, candles)

        # ORB 윈도우: range 필수 + 09:30 이후만 진입 허용 / VWAP: range 없어도 가능
        if not self._orb.has_range(stock_code) and not in_pb_window:
            return
        if not in_orb_entry and not in_pb_window:
            return

        # 직전 신호가 진입으로 이어지지 않아 등록을 해제한 종목은 잠시 재신호를 억제한다.
        retry_at = self._signal_retry_cooldown.get(stock_code, 0.0)
        if retry_at and time.monotonic() < retry_at:
            return

        vwap = agg.get_intraday_vwap() if agg else 0
        recent_candles = candles[-3:] if len(candles) >= 3 else candles
        recent_up = sum(1 for c in recent_candles if c.close > c.open)
        intraday_high = max(c.high for c in candles) if candles else current_price

        # ORB 돌파 체크 (ORB range가 설정된 경우에만)
        orb_signal = None
        orb_reason: str | None = None
        if self._orb.has_range(stock_code):
            orb_signal, orb_reason = self._orb.check_breakout_with_reason(
                stock_code=stock_code,
                current_price=current_price,
                current_volume=volume,
                intraday_vwap=vwap,
                recent_up_candles=recent_up,
                intraday_high=intraday_high,
                max_pullback_pct=self._cfg.get("entry_filters", {}).get("max_intraday_pullback_pct", 0.04),
                min_up_candles=self._cfg.get("entry_filters", {}).get("min_recent_up_candles", 2),
            )

        # 2차 윈도우: VWAP 눌림 재개 체크 (ORB 없어도 독립 동작)
        vwap_pb_signal = None
        vwap_reason: str | None = None
        is_vwap_fallback = False
        if not orb_signal and in_pb_window:
            intraday_low = min(c.low for c in candles) if candles else current_price
            vwap_pb_signal, vwap_reason = self._vwap_pullback.check_with_reason(
                stock_code,
                candles,
                current_price,
                vwap,
                intraday_low,
            )
            # ORB 없이 VWAP만으로 진입하는 fallback 경로: 강화 필터
            if vwap_pb_signal and not self._orb.has_range(stock_code):
                is_vwap_fallback = True
                fb_filters = self._cfg.get("vwap_fallback_filters", {})
                fb_min_up = fb_filters.get("min_recent_up_candles", 3)
                fb_min_candles = fb_filters.get("min_candles", 15)
                fb_up_window = fb_filters.get("lookback_candles", 5)
                recent_fb = candles[-fb_up_window:] if len(candles) >= fb_up_window else []
                fb_up_count = sum(1 for c in recent_fb if c.close > c.open)
                if len(candles) < fb_min_candles or fb_up_count < fb_min_up:
                    logger.info(
                        "VWAP fallback 강화 필터 차단",
                        stock_code=stock_code,
                        candles=len(candles),
                        up_count=fb_up_count,
                        required_candles=fb_min_candles,
                        required_up=fb_min_up,
                        strategy="daytrading",
                    )
                    vwap_pb_signal = None
                    # detector 는 이미 `_triggered` 에 등록했으므로 해제한다 —
                    # 신호가 존재하지도 않았는데 당일 1회를 소진하던 버그(2026-07-30).
                    self._release_signal_trigger(stock_code, is_orb=False)
                    # 강화 필터 차단도 거부사유로 남겨 진단에 노출
                    vwap_reason = (
                        f"vwap_fallback_weak(candles={len(candles)}<{fb_min_candles} or up={fb_up_count}<{fb_min_up})"
                    )

        if not orb_signal and not vwap_pb_signal:
            # 차단 사유 기록 — 같은 종목+같은 사유 30초 cooldown (스캘핑 패턴과 동일)
            # 시간대에 맞는 경로의 사유를 기록한다: VWAP 윈도우(10:30~14:30)에서는
            # VWAP 눌림이 주 경로이므로 vwap_reason 우선. ORB 윈도우에서는 orb_reason.
            # (둘 다 평가되면 시간대와 안 맞는 경로의 사유가 가려지던 사각지대 해소.)
            if in_pb_window:
                primary_reason = vwap_reason or orb_reason
            else:
                primary_reason = orb_reason or vwap_reason
            if primary_reason and self._scan_log_id and pipe_id:
                if self._block_record_allowed(stock_code, primary_reason):
                    try:
                        # 진입 피처 계측 — 거부 틱도 signal 과 동일 스키마로 남겨(2026-06-18)
                        # forward 상관 분석 모집단을 키운다(로깅 전용·매매 무영향).
                        await record_scan_detail(
                            self._db,
                            scan_log_id=self._scan_log_id,
                            stock_code=stock_code,
                            stock_name="",
                            phase="entry_rejected",
                            block_reason=primary_reason,
                            price_at_event=current_price,
                            context=rejected_entry_context(
                                current_price=current_price,
                                vwap=vwap,
                                intraday_high=intraday_high,
                                candles=candles,
                                volume=volume,
                                recent_up=recent_up,
                            ),
                            strategy_type="daytrading",
                            trading_mode=self._trading_mode,
                            pipeline_id=pipe_id,
                        )
                        await self._db.commit()
                    except Exception as e:
                        logger.debug("daytrading entry_rejected 기록 실패", error=str(e))
            return

        signal_detail = orb_signal.detail if orb_signal else vwap_pb_signal.detail if vwap_pb_signal else ""
        signal_type = "ORB돌파" if orb_signal else ("VWAP눌림재개(fallback)" if is_vwap_fallback else "VWAP눌림재개")
        logger.info(f"{signal_type} 감지", stock_code=stock_code, detail=signal_detail, strategy="daytrading")

        # scan_detail: 신호 감지 — entry_type으로 ORB/VWAP/fallback 구분
        entry_type = "orb_breakout" if orb_signal else ("vwap_fallback" if is_vwap_fallback else "vwap_pullback")
        ctx = {"vwap": vwap, "high": intraday_high, "volume": volume, "up_candles": recent_up, "entry_type": entry_type}
        # 진입 피처 계측 — 다음 전략튜닝 분석이 "수익 내는 진입조건"을 특정하도록 남긴다(게이트 무관).
        ctx.update(
            compute_entry_features(
                current_price=current_price,
                vwap=vwap,
                intraday_high=intraday_high,
                candles=candles,
                or_high=orb_signal.or_high if orb_signal else None,
                or_low=orb_signal.or_low if orb_signal else None,
            )
        )
        if orb_signal:
            ctx["or_high"] = orb_signal.or_high
            ctx["or_low"] = orb_signal.or_low
        if self._scan_log_id and pipe_id:
            await record_scan_detail(
                self._db,
                scan_log_id=self._scan_log_id,
                stock_code=stock_code,
                stock_name="",
                phase="signal",
                detail=signal_detail[:200],
                price_at_event=current_price,
                context=ctx,
                strategy_type="daytrading",
                trading_mode=self._trading_mode,
                pipeline_id=pipe_id,
            )

        # ── 3. AI 차단 필터 ──
        # 이 판단이 옳았는지는 나중에 forward 로만 검증할 수 있는데, `scan_detail.ai_decision_id`
        # 가 한 번도 채워진 적이 없어 종목·시각 ±90초 근접 조인에 의존해야 했다(2026-07-31).
        # 아래 phase 들에 id 를 실어 정확한 조인이 가능하게 한다.
        ai_decision_id: str | None = None
        if self._ai_role == "block_only":
            try:
                from app.common.logging.ai_decision_logger import save_ai_decision

                indicators = {
                    "entry_type": entry_type,
                    "price": current_price,
                    "vwap": vwap,
                    "or_high": orb_signal.or_high if orb_signal else 0,
                    "or_low": orb_signal.or_low if orb_signal else 0,
                    "intraday_high": intraday_high,
                    "volume": volume,
                }
                ai_result = await self._ai_advisor.safe_advise(
                    stock_code=stock_code,
                    indicators=indicators,
                )
                # ai_decision에 기록
                ai_record = await save_ai_decision(
                    self._db,
                    stock_code=stock_code,
                    decision=ai_result.decision,
                    confidence=ai_result.confidence,
                    reasoning=ai_result.reasoning,
                    strategy_type="daytrading",
                    trading_mode=self._trading_mode,
                    indicators=indicators,
                    provider="gemini",
                    model="gemini-2.5-flash",
                )
                ai_decision_id = ai_record.id
                if ai_result.decision == "sell" and ai_result.confidence >= 0.7:
                    logger.info(
                        "AI 차단",
                        stock_code=stock_code,
                        reason=ai_result.reasoning[:80],
                        strategy="daytrading",
                    )
                    if self._scan_log_id and pipe_id:
                        await record_scan_detail(
                            self._db,
                            scan_log_id=self._scan_log_id,
                            stock_code=stock_code,
                            stock_name="",
                            phase="ai_block",
                            detail=ai_result.reasoning[:200],
                            price_at_event=current_price,
                            ai_decision_id=ai_decision_id,
                            context=ctx,
                            strategy_type="daytrading",
                            trading_mode=self._trading_mode,
                            pipeline_id=pipe_id,
                        )
                    await self._db.commit()
                    self._release_signal_trigger(stock_code, is_orb=orb_signal is not None)
                    return
            except Exception as e:
                logger.warning(
                    "AI 호출 실패 (진입 허용)",
                    stock_code=stock_code,
                    error=str(e),
                    strategy="daytrading",
                )

        # ── 4. 주문 품질 필터 ──
        # 상한가 근접 판정용 prev_close 조회 — KIS get_price 응답의 change_price 로 역산.
        # 실패 시 0 전달해 filter 쪽에서 상한가 체크만 skip (다른 필터는 정상 동작).
        prev_close = 0.0
        try:
            _price_data = await self._kis_stock.get_price(stock_code)
            if _price_data.current_price > 0 and _price_data.change_price is not None:
                prev_close = float(_price_data.current_price - _price_data.change_price)
        except Exception as e:
            logger.debug("prev_close 조회 실패", stock_code=stock_code, error=str(e), strategy="daytrading")

        # 직전 5분 가격 변화율 — 5분 전 종가(또는 그 직전 봉) 대비 현재가.
        # candles 는 1분봉 리스트 (오래된 순). 5분 전 봉 = candles[-6] 의 close.
        pre5m_change_pct: float | None = None
        if len(candles) >= 6:
            ref = candles[-6].close
            if ref > 0:
                pre5m_change_pct = (current_price - ref) / ref

        # 신선한 모멘텀 — 직전 N분 안에 일중 신고가 갱신됐는지.
        # max(candles[-N:].high) > max(candles[:-N].high) → fresh.
        # 데이터 부족(len <= N)이면 None 으로 게이트 skip.
        recent_high_is_fresh: bool | None = None
        recent_high_window = self._cfg.get("entry_filters", {}).get("min_recent_high_window_min", 0)
        if recent_high_window > 0 and len(candles) > recent_high_window:
            recent_max = max(c.high for c in candles[-recent_high_window:])
            prior_max = max(c.high for c in candles[:-recent_high_window])
            recent_high_is_fresh = recent_max > prior_max

        ok, reason = await self._order_filter.check(
            self._kis_stock,
            stock_code,
            current_price,
            vwap,
            intraday_high,
            recent_up,
            prev_close=prev_close,
            pre5m_change_pct=pre5m_change_pct,
            recent_high_is_fresh=recent_high_is_fresh,
            recent_candle_close=candles[-1].close if candles else None,
        )
        if not ok:
            logger.info("진입 품질 차단", stock_code=stock_code, reason=reason, strategy="daytrading")
            if self._scan_log_id and pipe_id:
                await record_scan_detail(
                    self._db,
                    scan_log_id=self._scan_log_id,
                    stock_code=stock_code,
                    stock_name="",
                    phase="quality_block",
                    block_reason=reason,
                    price_at_event=current_price,
                    ai_decision_id=ai_decision_id,
                    context=ctx,
                    strategy_type="daytrading",
                    trading_mode=self._trading_mode,
                    pipeline_id=pipe_id,
                )
                await self._db.commit()
            # 품질 차단은 대개 일시적(직전 5분 모멘텀·스프레드 등)이므로 당일 기회를
            # 태우지 않는다 — 조건이 회복되면 쿨다운 후 재신호할 수 있게 해제.
            self._release_signal_trigger(stock_code, is_orb=orb_signal is not None)
            return

        # scan_detail: 품질 통과
        if self._scan_log_id and pipe_id:
            await record_scan_detail(
                self._db,
                scan_log_id=self._scan_log_id,
                stock_code=stock_code,
                stock_name="",
                phase="quality_pass",
                detail=signal_detail[:200],
                price_at_event=current_price,
                ai_decision_id=ai_decision_id,
                context=ctx,
                strategy_type="daytrading",
                trading_mode=self._trading_mode,
                pipeline_id=pipe_id,
            )

        # scan_detail: 전체 필터 통과 → 진입 승인
        if self._scan_log_id and pipe_id:
            await record_scan_detail(
                self._db,
                scan_log_id=self._scan_log_id,
                stock_code=stock_code,
                stock_name="",
                phase="entry_approved",
                ai_decision_id=ai_decision_id,
                detail=f"{signal_type} 진입 승인",
                price_at_event=current_price,
                context=ctx,
                strategy_type="daytrading",
                trading_mode=self._trading_mode,
                pipeline_id=pipe_id,
            )
            await self._db.commit()

        # ── 5. 매수 실행 ──
        await self._execute_buy(
            stock_code,
            current_price,
            trade_reason=signal_type,
            is_orb_signal=orb_signal is not None,
        )

    # ─── 주문 실행 ────────────────────────────────────────

    async def _execute_buy(
        self,
        stock_code: str,
        current_price: int,
        *,
        trade_reason: str | None = None,
        is_orb_signal: bool | None = None,
    ) -> None:
        """is_orb_signal: 진입 실패 시 detector '당일 1회' 소진을 되돌릴 대상 구분.
        None 이면 신호 경로가 아닌 호출(해제 대상 없음)."""
        # scan_detail 가드용 — _process_tick 동일 사유 (다른 전략 후보 종목 차단)
        pipe_id = self._pipeline_ids.get(stock_code)

        def release_on_failure() -> None:
            if is_orb_signal is not None:
                self._release_signal_trigger(stock_code, is_orb=is_orb_signal)

        if self._capital_manager:
            # 스캘핑과 동일한 progressive 사이징: 매수 직전 주문가능금액 × allocation_pct.
            # max_holdings·signal-tier 추가 분할 없이 매번 동일 비율을 그대로 투입한다.
            quantity, allocation = await self._capital_manager.calculate_quantity_progressive(
                self._strategy_type,
                current_price,
            )
            if quantity == 0:
                logger.info(
                    "가용자금 부족으로 매수 스킵",
                    stock_code=stock_code,
                    allocation=allocation,
                    price=current_price,
                    strategy=self._strategy_type,
                )
                release_on_failure()
                return
            logger.info(
                "포지션 사이징",
                allocation=allocation,
                quantity=quantity,
                price=current_price,
                score=trade_reason,
                stock_code=stock_code,
                strategy=self._strategy_type,
            )
        else:
            total_asset = await self._portfolio.get_total_asset()
            if total_asset <= 0:
                total_asset = DEFAULT_INITIAL_CAPITAL
            buy_amount = int(total_asset * self._ps_min_ratio)
            quantity = max(1, buy_amount // current_price)
        stock_name = await resolve_stock_name(self._db, stock_code, self._kis_stock)

        if not self._order_gateway:
            release_on_failure()
            return

        trade = None
        order_error: str | None = None
        try:
            trade = await self._order_gateway.execute_buy(
                strategy_type=self._strategy_type,
                stock_code=stock_code,
                quantity=quantity,
                price=0,  # 시장가
                estimated_price=current_price,
                stock_name=stock_name,
                trade_reason=trade_reason[:64] if trade_reason else None,
            )
        except Exception as e:
            order_error = str(e)[:200]
            logger.warning(
                "데이트레이딩 주문 실패",
                stock_code=stock_code,
                error=order_error,
                strategy="daytrading",
            )

        if trade and trade.status in BUY_SUCCESS_STATUSES:
            actual_price = trade.price or current_price
            await self._portfolio.update_after_buy(stock_code, stock_name, trade.quantity, actual_price)
            if self._capital_manager:
                await self._capital_manager.reserve(self._strategy_type, actual_price * trade.quantity)
            self._exit_mgr.record_entry(stock_code, float(actual_price))
            self._daily_trade_count += 1
            logger.info(
                "데이트레이딩 매수",
                stock_code=stock_code,
                stock_name=stock_name,
                price=actual_price,
                quantity=trade.quantity,
                strategy="daytrading",
            )
            if self._scan_log_id and pipe_id:
                try:
                    await record_scan_detail(
                        self._db,
                        scan_log_id=self._scan_log_id,
                        stock_code=stock_code,
                        stock_name=stock_name or "",
                        phase="entry",
                        detail=f"{trade_reason or ''} qty={trade.quantity}",
                        price_at_event=int(actual_price),
                        strategy_type="daytrading",
                        trading_mode=self._trading_mode,
                        pipeline_id=pipe_id,
                    )
                    await self._db.commit()
                except Exception as log_err:
                    logger.warning("entry 기록 실패", stock_code=stock_code, error=str(log_err))
            return

        # 주문 실패 → 당일 1회를 태우지 않고 해제 (미체결·거부는 신호 품질과 무관)
        release_on_failure()

        # 주문 실패 → scan_detail에 entry_rejected 기록 (UI에서 사유 확인 가능)
        fail_reason = (
            order_error
            or (trade.error_message if trade and trade.error_message else None)
            or f"주문 실패 status={getattr(trade, 'status', 'None')}"
        )
        if self._scan_log_id and pipe_id:
            try:
                await record_scan_detail(
                    self._db,
                    scan_log_id=self._scan_log_id,
                    stock_code=stock_code,
                    stock_name=stock_name or "",
                    phase="entry_rejected",
                    block_reason=f"KIS order failed: {fail_reason}",
                    detail=f"qty={quantity} price={current_price} reason={trade_reason}",
                    price_at_event=current_price,
                    strategy_type="daytrading",
                    trading_mode=self._trading_mode,
                    pipeline_id=pipe_id,
                )
                await self._db.commit()
            except Exception as log_err:
                logger.debug("entry_rejected 기록 실패", error=str(log_err))

    async def _execute_exit(self, holding, current_price: int, exit_signal) -> None:
        sell_qty = max(1, int(holding.quantity * exit_signal.sell_ratio))
        stock_name = await resolve_stock_name(self._db, holding.stock_code, self._kis_stock)

        if self._order_gateway:
            trade = await self._order_gateway.execute_sell(
                strategy_type=self._strategy_type,
                stock_code=holding.stock_code,
                quantity=sell_qty,
                price=0,
                estimated_price=int(exit_signal.current_price),
                stock_name=stock_name,
                trade_reason=exit_signal.reason[:64] if exit_signal.reason else "exit",
            )
        else:
            return

        if trade and trade.status in SELL_SUCCESS_STATUSES:
            self._mark_sell_pending(holding.stock_code)
            if self._capital_manager:
                await self._capital_manager.release(self._strategy_type, trade.price * trade.quantity)
            profit = calculate_net_profit(float(holding.average_buy_price), float(trade.price), trade.quantity)

            # 손실 기록
            if profit < 0:
                self._order_filter.record_loss(holding.stock_code)
                self._consecutive_losses += 1
                cooldown_min = self._cfg.get("risk", {}).get("consecutive_loss_cooldown_min", 30)
                max_consec = self._cfg.get("risk", {}).get("max_consecutive_losses", 3)
                if self._consecutive_losses >= max_consec:
                    self._cooldown_until = time.monotonic() + cooldown_min * 60
                    logger.warning(
                        "연속 손실 쿨다운",
                        count=self._consecutive_losses,
                        minutes=cooldown_min,
                        strategy="daytrading",
                    )
            else:
                self._consecutive_losses = 0

            total_asset = await self._portfolio.get_total_asset()
            self._risk_manager.record_trade(holding.stock_code, trade.total_amount, profit, total_asset)

            logger.info(
                "데이트레이딩 청산",
                stock_code=holding.stock_code,
                reason=exit_signal.reason,
                price=trade.price,
                profit=profit,
                strategy="daytrading",
            )

    # ─── 보유 종목 주기 청산 체크 ─────────────────────────

    async def _check_held_positions(self, now: datetime) -> None:
        """틱 미수신 종목에 대한 청산 체크 (30초마다)."""
        holdings = await self._portfolio.get_holdings()
        for h in holdings:
            if self._is_sell_pending(h.stock_code):
                continue
            try:
                price_data = await self._kis_stock.get_price(h.stock_code)
                current_price = price_data.current_price
                agg = self._candles.get(h.stock_code)
                vwap = agg.get_intraday_vwap() if agg else 0

                exit_signal = self._exit_mgr.check_exit(
                    h.stock_code,
                    current_price,
                    float(h.average_buy_price),
                    vwap,
                )
                if exit_signal:
                    await self._execute_exit(h, current_price, exit_signal)
            except Exception as e:
                logger.debug("보유종목 체크 실패", stock_code=h.stock_code, error=str(e))

    # ─── 강제 청산 ────────────────────────────────────────

    async def _force_exit_all(self) -> None:
        """미청산 포지션 전량 시장가 매도. 매 cycle 호출 안전 (sell_pending skip).

        매 분 호출되어도 이미 매도 주문 보낸 종목은 sell_pending 으로 표시되어 skip.
        보유 0이면 자연스럽게 no-op.
        """
        holdings = await self._portfolio.get_holdings()
        for h in holdings:
            # sell_pending: 직전 cycle 매도 주문 보낸 종목 — 중복 매도 방지
            if self._is_sell_pending(h.stock_code):
                continue
            try:
                stock_name = await resolve_stock_name(self._db, h.stock_code, self._kis_stock)
                logger.warning("강제 청산", stock_code=h.stock_code, quantity=h.quantity, strategy="daytrading")
                if self._order_gateway:
                    trade = await self._order_gateway.execute_sell(
                        strategy_type=self._strategy_type,
                        stock_code=h.stock_code,
                        quantity=h.quantity,
                        price=0,
                        estimated_price=int(h.average_buy_price),
                        stock_name=stock_name,
                        trade_reason="market_close",
                    )
                    if trade and trade.status in SELL_SUCCESS_STATUSES:
                        self._mark_sell_pending(h.stock_code)
                        if self._capital_manager:
                            await self._capital_manager.release(self._strategy_type, trade.price * trade.quantity)
                    elif trade and trade.status == "rejected":
                        err = trade.error_message or ""
                        if "장종료" in err or "장마감" in err:
                            from app.common.market.hours import get_schedule

                            schedule = get_schedule(self._trading_mode)
                            next_open = schedule.next_tradable_time(datetime.now(KST))
                            logger.info(
                                "강제 청산 장종료 → 다음 거래 시간에 재시도",
                                stock_code=h.stock_code,
                                next_retry=next_open.strftime("%m/%d %H:%M"),
                                strategy="daytrading",
                            )
                        else:
                            logger.error(
                                "강제 청산 실패",
                                stock_code=h.stock_code,
                                error=err,
                                strategy="daytrading",
                            )
                    else:
                        logger.error("강제 청산 실패", stock_code=h.stock_code, strategy="daytrading")
            except Exception as e:
                logger.error("강제 청산 오류", stock_code=h.stock_code, error=str(e), strategy="daytrading")
