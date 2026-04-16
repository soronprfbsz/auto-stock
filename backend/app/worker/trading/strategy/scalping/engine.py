"""Trading Engine 메인 루프"""

import asyncio
import os
import json
import time
from datetime import datetime, timedelta, timezone

import redis.asyncio as aioredis
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.logging.scan_detail_logger import record_scan_detail
from app.common.market.calendar import is_kr_business_day
from app.common.market.timezone import KST
from app.common.stock.resolver import resolve_stock_name
from app.config import settings
from app.domains.ai_log.models import AiDecision
from app.domains.scan_log.models import ScanLog
from app.domains.setting.repositories import SettingRepository
from app.domains.trade.models import Trade as TradeModel
from app.worker.trading.ai_advisor.config import create_ai_advisor
from app.worker.trading.core.constants import (
    AI_BLOCK_MIN_CONFIDENCE,
    EVAL_COOLDOWN_SEC,
    MARKET_CLOSE_EXIT_HOUR,
    MARKET_CLOSE_EXIT_MIN,
    MARKET_OPEN_BUFFER_MIN,
)
from app.worker.trading.core.defaults import (
    ATR_PERIOD,
    DEFAULT_INITIAL_CAPITAL,
    HOLDING_CHECK_INTERVAL_SEC,
    MAX_CANDLES_TRACKED,
    MIN_CANDLES_FOR_EVAL,
    STREAM_KEY,
)
from app.worker.trading.core.engine_base import EngineBase
from app.worker.trading.executor.risk_manager import RiskManager, calculate_net_profit
from app.worker.trading.executor.trade_verifier import verify_today_trades
from app.worker.trading.strategy.scalping.candle import CandleAggregator
from app.worker.trading.strategy.scalping.exit_manager import ExitManager
from app.worker.trading.strategy.scalping.indicators.atr import AtrIndicator
from app.worker.trading.strategy.scalping.strategies.registry import create_strategy

logger = structlog.get_logger()

CONSUMER_GROUP = "trading-engine"
CONSUMER_NAME = "engine-1"
MARKET_OPEN_HOUR = 9
MARKET_OPEN_MIN = 0
EXIT_RETRY_COOLDOWN_SEC = 180


class TradingEngine(EngineBase):
    """매매 판단 + 주문 실행 엔진"""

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
            strategy_config=strategy_config,
            order_gateway=order_gateway,
            capital_manager=capital_manager,
            default_strategy_type="scalping",
        )

        # AI
        self._ai_advisor = None  # _load_config에서 전략 타입에 맞게 생성

        # 설정 기반 모듈 (start에서 로드)
        self._strategy = None
        self._risk_manager = None
        self._exit_manager = None
        self._active_config: dict = strategy_config or {}

        # 종목별 1분봉 캔들 어그리게이터
        self._candles: dict[str, CandleAggregator] = {}

        # Phase 2: SCALPING_TICK_MODE = off | shadow | paper | live
        _mode_raw = os.environ.get("SCALPING_TICK_MODE", os.environ.get("SCALPING_TICK_SHADOW", "")).lower()
        if _mode_raw in ("1", "true", "yes"):
            _mode_raw = "shadow"
        self._tick_mode: str = _mode_raw if _mode_raw in ("shadow", "paper", "live") else "off"
        self._tick_shadow_enabled: bool = self._tick_mode != "off"

        self._tick_evaluator = None
        self._tick_entry_executor = None
        self._tick_exit_rules = None
        self._tick_circuit_breaker = None
        self._tick_shadow_signal_count: int = 0

        if self._tick_mode != "off":
            from app.worker.trading.strategy.scalping.tick_evaluator import TickEventEvaluator

            self._tick_evaluator = TickEventEvaluator(min_signals=2)
            logger.info("스캘핑 tick mode 활성화", mode=self._tick_mode, strategy=self._strategy_type)

        if self._tick_mode in ("paper", "live"):
            from app.worker.trading.strategy.scalping.circuit_breaker import TickCircuitBreaker
            from app.worker.trading.strategy.scalping.tick_entry import TickEntryExecutor
            from app.worker.trading.strategy.scalping.tick_exit_rules import TickExitRules
            from app.worker.trading.core.defaults import (
                TICK_CB_MAX_DAILY_ENTRIES,
                TICK_CB_MAX_DAILY_LOSSES,
                TICK_CB_REENTRY_COOLDOWN_SEC,
                TICK_POSITION_RATIO,
            )

            self._tick_exit_rules = TickExitRules()
            self._tick_circuit_breaker = TickCircuitBreaker(
                max_daily_losses=TICK_CB_MAX_DAILY_LOSSES,
                max_daily_entries=TICK_CB_MAX_DAILY_ENTRIES,
                reentry_cooldown_sec=TICK_CB_REENTRY_COOLDOWN_SEC,
            )
            self._tick_entry_executor = TickEntryExecutor(
                exit_rules=self._tick_exit_rules,
                circuit_breaker=self._tick_circuit_breaker,
                position_ratio=TICK_POSITION_RATIO,
            )
            logger.info("스캘핑 tick paper trading 활성화", strategy=self._strategy_type)

        # 누적 거래량 캐시: 종목코드 → 이전 누적 거래량 (구간 거래량 계산용)
        self._prev_acc_volume: dict[str, int] = {}

        # AI 호출 쿨다운: 종목코드 → 마지막 AI 호출 timestamp
        self._last_eval: dict[str, float] = {}

        # 상태 로그용 카운터
        self._tick_count: int = 0
        self._last_status_log: float = 0.0
        self._signal_count: int = 0
        self._quality_block_count: int = 0
        self._quality_block_reasons: dict[str, int] = {}
        self._entry_counts: dict[str, int] = {}
        self._reentry_block_until: dict[str, datetime] = {}
        self._entry_blocked_stocks: dict[str, str] = {}
        self._exit_retry_after: dict[str, float] = {}
        self._exit_in_progress: set[str] = set()
        # _sell_pending 은 EngineBase 에서 초기화
        self._gap_down_blocked_stocks: set[str] = set()  # 갭하락 억제 종목 (일별 초기화)
        self._state_date: str = ""
        self._entry_min_candles: int = MIN_CANDLES_FOR_EVAL

        # 종목별 병렬 틱 처리를 위한 락
        self._stock_locks: dict[str, asyncio.Lock] = {}
        self._db_lock = asyncio.Lock()

        # position_sizing 기본값 (_load_config에서 덮어씀)
        self._parse_common_position_sizing(None)

    async def _safe_commit(self) -> None:
        """DB commit을 락으로 보호 — 종목별 병렬 처리 시 세션 안전 보장"""
        async with self._db_lock:
            await self._db.commit()

    async def _safe_rollback(self) -> None:
        async with self._db_lock:
            await self._db.rollback()

    async def _load_config(self) -> None:
        """DB에서 활성 전략/리스크/청산 설정 로드 (injected config이 있으면 우선 사용)"""
        repo = SettingRepository(self._db)

        if self._injected_config:
            config = self._injected_config
        else:
            strategy_cfg = await repo.find_active_strategy_config("strategy")
            config = strategy_cfg.config if strategy_cfg else None

        # 전략 설정
        if config:
            self._active_config = config
            strategy_type = config.get("strategy_type", "default")
            self._ai_advisor = create_ai_advisor(strategy_type=strategy_type, custom_prompt=config.get("ai_prompt"))
            self._strategy = create_strategy(
                strategy_type=strategy_type,
                indicator_config=config.get("indicators", {}),
                ai_advisor=self._ai_advisor,
                strategy_params=config,
            )
            self._entry_min_candles = max(1, int(config.get("min_data_length", MIN_CANDLES_FOR_EVAL)))
            exit_config = config.get("exit_rules", {})
            self._exit_manager = ExitManager(exit_config)
            logger.info(
                "전략 설정 로드",
                type=config.get("strategy_type"),
                strategy=self._strategy_type,
            )
        else:
            self._active_config = {}
            from app.worker.trading.strategy.scalping.indicators.registry import create_default_registry
            from app.worker.trading.strategy.scalping.strategies.default import DefaultStrategy

            self._ai_advisor = create_ai_advisor(strategy_type="default")
            registry = create_default_registry()
            self._strategy = DefaultStrategy(registry, self._ai_advisor)
            self._exit_manager = ExitManager()
            self._entry_min_candles = MIN_CANDLES_FOR_EVAL
            logger.info("기본 전략 사용 (DB 설정 없음)", strategy=self._strategy_type)

        # 리스크 설정: config 내부 risk 필드 우선, 없으면 별도 risk config 폴백
        risk_config = {}
        if config and config.get("risk"):
            risk_config = config["risk"]
        else:
            risk_cfg = await repo.find_active_strategy_config("risk")
            risk_config = risk_cfg.config if risk_cfg else {}
        self._risk_manager = RiskManager(risk_config)

        # position_sizing 설정 로드 (없으면 리스크 매니저 기본값으로 fallback)
        ps = (config or {}).get("position_sizing", {})
        self._ps_min_ratio: float = ps.get("min_ratio", 0.25)
        self._ps_base_ratio: float = ps.get("base_ratio", 0.35)
        self._ps_max_ratio: float = ps.get("max_ratio", 0.50)

        # 당일 시가 캐시 (장중 재시작 복원 용)
        self._daily_open_cache: dict[str, float] = {}

    async def _execute_exit(self, holding, current_price: int, exit_signal) -> bool:
        """청산 실행. 성공 시 True 반환."""
        sell_qty = max(1, int(holding.quantity * exit_signal.sell_ratio))
        stock_name = await resolve_stock_name(self._db, holding.stock_code, self._kis_stock)
        trade = await self._execute_sell(
            holding.stock_code,
            sell_qty,
            current_price,
            stock_name=stock_name,
            trade_reason=exit_signal.reason[:64] if exit_signal.reason else "exit",
        )
        if trade.status in ("filled", "simulated"):
            self._clear_exit_retry(holding.stock_code)
            self._mark_sell_pending(holding.stock_code)
            if self._capital_manager:
                self._capital_manager.release(self._strategy_type, trade.price * trade.quantity)
            # holding은 건드리지 않음 — KIS sync가 실제 잔고 기반으로 갱신
            profit = calculate_net_profit(float(holding.average_buy_price), float(trade.price), trade.quantity)
            total_asset = await self._portfolio.get_total_asset()
            self._risk_manager.record_trade(holding.stock_code, trade.total_amount, profit, total_asset)
            self._record_exit_result(holding.stock_code, profit, exit_reason=exit_signal.reason)
            return True
        elif trade.status == "rejected":
            self._schedule_exit_retry(holding.stock_code, trade.error_message or "order_rejected")
            logger.warning(
                "청산 주문 거부",
                stock_code=holding.stock_code,
                error=trade.error_message,
                strategy=self._strategy_type,
            )
        return False

    def _can_check_exit_now(self, now_kst: datetime) -> bool:
        if not is_kr_business_day(now_kst):
            return False
        current_min = now_kst.hour * 60 + now_kst.minute
        market_open_min = MARKET_OPEN_HOUR * 60 + MARKET_OPEN_MIN
        market_close_min = MARKET_CLOSE_EXIT_HOUR * 60 + MARKET_CLOSE_EXIT_MIN
        return market_open_min <= current_min < market_close_min

    def _is_exit_retry_blocked(self, stock_code: str, now_mono: float) -> bool:
        retry_after = self._exit_retry_after.get(stock_code, 0.0)
        return now_mono < retry_after

    def _schedule_exit_retry(self, stock_code: str, reason: str, delay_sec: int = EXIT_RETRY_COOLDOWN_SEC) -> None:
        retry_after = time.monotonic() + delay_sec
        self._exit_retry_after[stock_code] = retry_after
        logger.warning(
            "청산 재시도 대기",
            stock_code=stock_code,
            delay_sec=delay_sec,
            reason=reason,
            strategy=self._strategy_type,
        )

    def _clear_exit_retry(self, stock_code: str) -> None:
        self._exit_retry_after.pop(stock_code, None)

    def _begin_exit_processing(self, stock_code: str) -> bool:
        if stock_code in self._exit_in_progress:
            return False
        self._exit_in_progress.add(stock_code)
        return True

    def _end_exit_processing(self, stock_code: str) -> None:
        self._exit_in_progress.discard(stock_code)

    def _reset_intraday_state_if_needed(self) -> None:
        today = datetime.now(KST).strftime("%Y-%m-%d")
        if today == self._state_date:
            return
        self._state_date = today
        self._entry_counts.clear()
        self._reentry_block_until.clear()
        self._entry_blocked_stocks.clear()
        self._gap_down_blocked_stocks.clear()
        if self._tick_exit_rules:
            self._tick_exit_rules.reset_daily()
        if self._tick_circuit_breaker:
            self._tick_circuit_breaker.reset_daily()

    @staticmethod
    def _is_non_tradable_order_error(message: str) -> bool:
        if not message:
            return False
        keywords = (
            "매매불가",
            "주문불가",
            "매수불가",
            "매도불가",
            "거래불가",
            "모의투자 주문처리가 안되었습니다",
        )
        return any(keyword in message for keyword in keywords)

    def _block_entry_stock(self, stock_code: str, reason: str) -> None:
        self._reset_intraday_state_if_needed()
        self._entry_blocked_stocks[stock_code] = reason
        logger.warning(
            "스캘핑 종목 진입 차단 등록",
            stock_code=stock_code,
            reason=reason,
            strategy=self._strategy_type,
        )

    def _can_open_position(self, stock_code: str) -> tuple[bool, str]:
        self._reset_intraday_state_if_needed()
        blocked_reason = self._entry_blocked_stocks.get(stock_code)
        if blocked_reason:
            return False, f"주문 실패 차단 종목 ({blocked_reason})"

        cfg = self._active_config
        max_daily_entries = cfg.get("max_daily_entries_per_stock", 2)
        if self._entry_counts.get(stock_code, 0) >= max_daily_entries:
            return False, f"종목별 일일 진입 횟수 제한({max_daily_entries}회)"

        blocked_until = self._reentry_block_until.get(stock_code)
        if blocked_until and datetime.now(KST) < blocked_until.astimezone(KST):
            remaining = int((blocked_until.astimezone(KST) - datetime.now(KST)).total_seconds() // 60) + 1
            return False, f"손실 후 재진입 대기 중 ({remaining}분)"
        return True, "OK"

    def _record_successful_entry(self, stock_code: str) -> None:
        self._reset_intraday_state_if_needed()
        self._entry_counts[stock_code] = self._entry_counts.get(stock_code, 0) + 1

    def _record_exit_result(self, stock_code: str, profit: float, exit_reason: str = "") -> None:
        self._reset_intraday_state_if_needed()
        # 수익 청산(익절·트레일링)은 재진입 즉시 허용
        if exit_reason in ("take_profit", "partial_take_profit", "trailing_stop"):
            return
        cfg = self._active_config
        if exit_reason == "time_exit":
            cooldown_min = cfg.get("fast_fail_reentry_cooldown_minutes", 3)
        else:
            # stop_loss 또는 기타 (실제 하락 추세 가능성 → 더 긴 대기)
            cooldown_min = cfg.get("stop_loss_reentry_cooldown_minutes", 15)
        if profit < 0 and cooldown_min > 0:
            self._reentry_block_until[stock_code] = datetime.now(timezone.utc) + timedelta(minutes=cooldown_min)

    @staticmethod
    def _compute_adx(
        highs: list[float], lows: list[float], closes: list[float], period: int = 14
    ) -> tuple[float, float, float] | None:
        """Wilder 스무딩 ADX + ±DI 계산 (최신 인덱스 0 기준).

        Returns:
            (adx, plus_di, minus_di) 또는 데이터 부족 시 None.
            plus_di > minus_di: 상승 추세
            minus_di > plus_di: 하락 추세
        """
        # 인덱스 0이 최신 → 과거순으로 뒤집어 계산
        highs = list(reversed(highs))
        lows = list(reversed(lows))
        closes = list(reversed(closes))

        min_len = period * 2 + 1
        if len(closes) < min_len:
            return None

        tr_list, plus_dm_list, minus_dm_list = [], [], []
        for i in range(1, len(closes)):
            h, l, pc = highs[i], lows[i], closes[i - 1]
            tr = max(h - l, abs(h - pc), abs(l - pc))
            up = highs[i] - highs[i - 1]
            dn = lows[i - 1] - lows[i]
            plus_dm = up if up > dn and up > 0 else 0.0
            minus_dm = dn if dn > up and dn > 0 else 0.0
            tr_list.append(tr)
            plus_dm_list.append(plus_dm)
            minus_dm_list.append(minus_dm)

        # Wilder 초기 스무딩 (첫 period 합산)
        atr = sum(tr_list[:period])
        plus_dm_s = sum(plus_dm_list[:period])
        minus_dm_s = sum(minus_dm_list[:period])

        dx_list: list[float] = []
        last_plus_di = 0.0
        last_minus_di = 0.0
        for i in range(period, len(tr_list)):
            atr = atr - atr / period + tr_list[i]
            plus_dm_s = plus_dm_s - plus_dm_s / period + plus_dm_list[i]
            minus_dm_s = minus_dm_s - minus_dm_s / period + minus_dm_list[i]
            last_plus_di = 100 * plus_dm_s / atr if atr > 0 else 0.0
            last_minus_di = 100 * minus_dm_s / atr if atr > 0 else 0.0
            di_sum = last_plus_di + last_minus_di
            dx = 100 * abs(last_plus_di - last_minus_di) / di_sum if di_sum > 0 else 0.0
            dx_list.append(dx)

        if len(dx_list) < period:
            return None

        # ADX = Wilder 스무딩된 DX
        adx = sum(dx_list[:period]) / period
        for dx in dx_list[period:]:
            adx = (adx * (period - 1) + dx) / period

        return round(adx, 2), round(last_plus_di, 2), round(last_minus_di, 2)

    async def _check_regime(self, stock_code: str, current_price: int) -> tuple[bool, str]:
        """레짐 필터: 시장 급락 차단 + 갭하락 차단 + 종목 하락 추세 차단.

        모멘텀 눌림목 매수 전략에 정합한 3단계 레짐 필터.
        Returns (pass, reason) — pass=True이면 진입 허용.
        """
        cfg = self._active_config
        if not cfg.get("regime_filter_enabled", True):
            return True, ""

        self._reset_intraday_state_if_needed()

        # ── 1. 시장 전체 급락 차단 (KOSPI 지수, Redis 5분 캐시) ──────────────
        # 지수 급락 중 개별 과매도 신호는 반등이 아닌 추세 하락 중간 단계일 가능성↑
        market_crash_threshold: float = cfg.get("market_crash_threshold", -0.015)
        if self._kis_stock:
            try:
                cache_key = "market:kospi_change_rate:cache"
                cached = await self._redis.get(cache_key)
                if cached is None:
                    kospi_change_pct = await self._kis_stock.get_index_change_rate("0001")
                    await self._redis.set(cache_key, str(kospi_change_pct), ex=300)
                else:
                    kospi_change_pct = float(cached)
                if kospi_change_pct / 100 < market_crash_threshold:
                    return False, f"시장 급락 차단 (KOSPI {kospi_change_pct:.2f}%)"
            except Exception:
                pass  # API 실패 시 시장 체크 스킵

        # ── 2. 갭하락 차단 (일별 캐시, 당일 1회 판단) ────────────────────────
        # 전일 대비 갭하락 시가는 매도 세력이 해소되지 않은 상태 → 눌림목 아닌 추가 하락 위험
        if stock_code in self._gap_down_blocked_stocks:
            return False, "갭하락 차단 종목 (당일)"

        max_gap_down_pct: float = cfg.get("max_gap_down_pct", -0.02)
        open_price = self._daily_open_cache.get(stock_code, 0)
        if open_price > 0 and self._kis_stock:
            try:
                price_data = await self._kis_stock.get_price(stock_code)
                change_price = getattr(price_data, "change_price", 0)
                fetched_open = getattr(price_data, "open_price", 0)
                prev_close = int(current_price) - int(change_price)
                ref_open = open_price if open_price > 0 else fetched_open
                if prev_close > 0 and ref_open > 0:
                    gap_pct = (ref_open - prev_close) / prev_close
                    if gap_pct < max_gap_down_pct:
                        self._gap_down_blocked_stocks.add(stock_code)
                        return False, f"갭하락 차단 ({gap_pct:.1%})"
            except Exception:
                pass

        # ── 3. 종목 하락 추세 차단 (-DI > +DI이고 ADX 강한 경우만) ─────────
        # 핵심: 상승 추세(+DI > -DI)는 허용 — 눌림목 반등의 최적 환경
        # 하락 추세(-DI > +DI)이면서 ADX가 강할 때만 차단
        adx_threshold: float = cfg.get("adx_trending_threshold", 25.0)
        adx_min_candles: int = cfg.get("adx_min_candles", 30)
        agg = self._candles.get(stock_code)
        if agg and agg.candle_count >= adx_min_candles:
            highs = agg.get_highs()
            lows = agg.get_lows()
            closes = agg.get_closes()
            adx_result = self._compute_adx(highs, lows, closes)
            if adx_result is not None:
                adx_val, plus_di, minus_di = adx_result
                if adx_val > adx_threshold and minus_di > plus_di:
                    return False, f"하락 추세 차단 (ADX {adx_val:.1f}, -DI {minus_di:.1f} > +DI {plus_di:.1f})"

        return True, ""

    @staticmethod
    def _safe_ratio(numerator: int, denominator: int) -> float:
        if denominator <= 0:
            return float("inf") if numerator > 0 else 1.0
        return numerator / denominator

    def _get_orderbook_quality(
        self,
        asking,
        *,
        min_top_bid_ask_ratio: float,
        min_top3_bid_ask_ratio: float,
    ) -> tuple[bool, str, float, float]:
        bid_volumes = list(getattr(asking, "bid_volumes", []) or [])
        ask_volumes = list(getattr(asking, "ask_volumes", []) or [])
        if not bid_volumes or not ask_volumes:
            return True, "", 1.0, 1.0

        top_bid_ratio = self._safe_ratio(int(bid_volumes[0]), int(ask_volumes[0]))
        top3_bid_ratio = self._safe_ratio(sum(int(v) for v in bid_volumes[:3]), sum(int(v) for v in ask_volumes[:3]))

        if top_bid_ratio < min_top_bid_ask_ratio:
            return False, f"매수호가 우위 부족 ({top_bid_ratio:.2f}x)", top_bid_ratio, top3_bid_ratio
        if top3_bid_ratio < min_top3_bid_ask_ratio:
            return False, f"상위 호가 잔량 우위 부족 ({top3_bid_ratio:.2f}x)", top_bid_ratio, top3_bid_ratio
        return True, "", top_bid_ratio, top3_bid_ratio

    async def _entry_quality_check(self, stock_code: str, current_price: int) -> tuple[bool, str]:
        """모멘텀 눌림목 매수 전략: 유동성·스프레드·호가 잔량·시가 이탈 검사.

        모멘텀 예외 경로(momentum_exception) 제거 — 전략 철학(눌림목) 일관성 유지.
        """
        if not self._kis_stock:
            return True, ""

        cfg = self._active_config
        min_trading_value = cfg.get("min_trading_value", 300_000_000)
        max_spread_pct = cfg.get("max_spread_pct", 0.015)
        min_top_bid_ask_ratio = cfg.get("min_top_bid_ask_ratio", 1.1)
        min_top3_bid_ask_ratio = cfg.get("min_top3_bid_ask_ratio", 1.05)
        max_open_drop_pct = cfg.get("max_open_drop_pct", -0.01)

        try:
            price_data = await self._kis_stock.get_price(stock_code)
            trading_value = getattr(price_data, "trading_value", 0)
            open_price = self._daily_open_cache.get(stock_code, getattr(price_data, "open_price", 0))

            # 시가 대비 과도 하락 차단 (모멘텀 반전 여부 확인)
            # 눌림목 전략: 시가 대비 -1% 초과 하락 = 단순 눌림이 아닌 추세 반전 가능성
            if open_price > 0 and (current_price - open_price) / open_price < max_open_drop_pct:
                return False, f"시가 대비 과도 하락 ({(current_price - open_price) / open_price:.1%})"

            if trading_value < min_trading_value:
                return False, f"거래대금 부족 ({trading_value // 100_000_000}억)"

            asking = await self._kis_stock.get_asking_price(stock_code)
            spread = 0.0
            if asking.ask_prices and asking.bid_prices and asking.bid_prices[0] > 0:
                spread = (asking.ask_prices[0] - asking.bid_prices[0]) / asking.bid_prices[0]
            if spread > max_spread_pct:
                return False, f"호가 스프레드 과다 ({spread:.2%})"

            orderbook_pass, orderbook_reason, _, _ = self._get_orderbook_quality(
                asking,
                min_top_bid_ask_ratio=min_top_bid_ask_ratio,
                min_top3_bid_ask_ratio=min_top3_bid_ask_ratio,
            )
            if not orderbook_pass:
                return False, orderbook_reason

        except Exception as e:
            logger.warning(
                "스캘핑 진입 품질 조회 실패",
                stock_code=stock_code,
                error=str(e),
                strategy=self._strategy_type,
            )
            return False, "진입 품질 조회 실패"

        return True, ""

    async def _preload_candles(self) -> None:
        """엔진 시작 시 구독 종목의 과거 분봉을 KIS API로 사전 로드."""
        if not self._kis_stock:
            return
        try:
            # Redis에서 현재 구독 중인 종목 목록 조회
            from app.domains.scan_log.models import ScanLog

            recent_scan = (
                await self._db.execute(
                    select(ScanLog)
                    .where(ScanLog.strategy_type == "scalping", ScanLog.trading_mode == self._trading_mode)
                    .order_by(ScanLog.scanned_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()

            if not recent_scan:
                return

            from app.domains.scan_detail.models import ScanDetail

            details = (
                (
                    await self._db.execute(
                        select(ScanDetail).where(
                            ScanDetail.scan_log_id == recent_scan.id, ScanDetail.phase == "candidate"
                        )
                    )
                )
                .scalars()
                .all()
            )

            stock_codes = [d.stock_code for d in details]
            if not stock_codes:
                return

            from app.worker.trading.strategy.scalping.candle import Candle

            loaded = 0
            for code in stock_codes:
                try:
                    minutes = await self._kis_stock.get_minute_chart(code)
                    if not minutes:
                        continue
                    candles = [
                        Candle(
                            timestamp=datetime.now(KST).replace(
                                hour=int(m.time[:2]),
                                minute=int(m.time[2:4]),
                                second=0,
                                microsecond=0,
                            ),
                            open=float(m.open_price),
                            high=float(m.high_price),
                            low=float(m.low_price),
                            close=float(m.close_price),
                            volume=m.volume,
                        )
                        for m in reversed(minutes)  # KIS는 최신→과거 순, reversed로 오름차순
                        if len(m.time) >= 4
                    ]
                    if candles:
                        agg = CandleAggregator(max_candles=MAX_CANDLES_TRACKED)
                        agg.preload(candles)
                        self._candles[code] = agg
                        loaded += 1
                except Exception as e:
                    logger.warning(
                        "분봉 사전 로드 실패",
                        stock_code=code,
                        error=str(e),
                        strategy=self._strategy_type,
                    )
            if loaded:
                logger.info(
                    "분봉 사전 로드 완료",
                    stocks=loaded,
                    candles={k: len(v.get_closes()) for k, v in self._candles.items()},
                    strategy=self._strategy_type,
                )
        except Exception as e:
            logger.warning("분봉 사전 로드 전체 실패 (무시)", error=str(e), strategy=self._strategy_type)

    async def _seed_tick_evaluator(self, stock_code: str) -> None:
        """TickEventEvaluator 에 전일 종가 + 20일 평균 거래량을 주입한다.

        Shadow mode 에서 모멘텀 돌파(#4) / 거래량 스파이크(#3) 신호가 정상 동작하려면
        각 종목의 전일 종가와 일평균 거래량이 필요하다. 신규 종목 첫 틱 시 1회 호출.
        get_daily_price(period='D') 로 최근 20영업일 일봉을 조회해 캐시한다.
        """
        if self._tick_evaluator is None or not self._kis_stock:
            return
        try:
            daily = await self._kis_stock.get_daily_price(stock_code, period="D")
            if not daily or len(daily) < 2:
                return
            # daily[0] = 당일(또는 최근 거래일), daily[1:] = 이전 거래일
            prev_close = float(daily[1].close_price) if daily[1].close_price > 0 else 0.0
            recent = daily[1:21]
            volumes = [int(d.volume) for d in recent if d.volume > 0]
            avg_vol = sum(volumes) // len(volumes) if volumes else 0

            if prev_close > 0:
                self._tick_evaluator.update_prev_close(stock_code, prev_close)
            if avg_vol > 0:
                self._tick_evaluator.update_day_avg_volume(stock_code, avg_vol)
            logger.debug(
                "tick evaluator seed",
                stock_code=stock_code,
                prev_close=prev_close,
                avg_vol=avg_vol,
                strategy=self._strategy_type,
            )
        except Exception as e:
            logger.debug("tick evaluator seed 실패", stock_code=stock_code, error=str(e))

    async def _poll_asking_prices(self) -> None:
        """[Phase 1 Shadow] 추적 종목 호가를 REST로 2초 간격 폴링 → evaluator 주입.

        웹소켓 H0STASP0 구독은 MAX_WS_SUBSCRIPTIONS(40) 쿼터를 소모하므로,
        Phase 1 에서는 REST `get_asking_price` 폴링으로 대체한다.
        실전(20 req/s) 기준 6종목 × 1 req/2s = 3 req/s — 여유 충분.
        mock(4 req/s) 에서는 종목 수에 따라 간격 자동 조절.
        """
        from app.worker.trading.strategy.scalping.orderbook import OrderbookSnapshot

        poll_interval = 2.0
        while self._is_running:
            try:
                codes = list(self._candles.keys())[:10]  # 최대 10종목
                for code in codes:
                    if not self._is_running:
                        break
                    try:
                        asking = await self._kis_stock.get_asking_price(code)
                        if asking and asking.bid_prices and asking.bid_prices[0] > 0:
                            self._tick_evaluator.on_orderbook(
                                code,
                                {
                                    "type": "asking",
                                    "ask_prices": asking.ask_prices,
                                    "bid_prices": asking.bid_prices,
                                    "ask_qtys": asking.ask_volumes,
                                    "bid_qtys": asking.bid_volumes,
                                    "total_ask_qty": sum(asking.ask_volumes),
                                    "total_bid_qty": sum(asking.bid_volumes),
                                },
                            )
                    except Exception:
                        pass  # rate limit 등 — 다음 폴 사이클에서 재시도
                await asyncio.sleep(poll_interval)
            except asyncio.CancelledError:
                break
            except Exception:
                await asyncio.sleep(poll_interval)

    async def _restore_daily_open_price(self) -> None:
        """장중 재시작 시 당일 정확한 시가를 KIS API로 조회 및 캐시."""
        if not self._kis_stock:
            return

        try:
            from app.common.market.timezone import now_kst

            now = now_kst()

            # 장중 재시작만 처리 (09:00 이후)
            if now.hour < 9:
                return

            # 보유 종목 조회
            holdings = await self._portfolio.get_holdings()
            if not holdings:
                return

            holding_codes = [h.stock_code for h in holdings]
            logger.info(
                "당일 시가 복구 시작",
                stocks=len(holding_codes),
                strategy=self._strategy_type,
            )

            for stock_code in holding_codes:
                try:
                    # 일봉 조회 (당일 시가만 필요)
                    daily = await self._kis_stock.get_daily_price(stock_code, period="D")
                    if daily:
                        today_open = float(daily[0].open_price)
                        if today_open > 0:
                            self._daily_open_cache[stock_code] = today_open
                            logger.debug(
                                "당일 시가 복구",
                                stock_code=stock_code,
                                open_price=today_open,
                                strategy=self._strategy_type,
                            )
                except Exception as e:
                    logger.warning(
                        "시가 복구 실패",
                        stock_code=stock_code,
                        error=str(e),
                        strategy=self._strategy_type,
                    )
        except Exception as e:
            logger.error("시가 복구 루틴 실패 (무시)", error=str(e), strategy=self._strategy_type)

    async def _get_latest_scan_log(self) -> ScanLog | None:
        return (
            await self._db.execute(
                select(ScanLog)
                .where(
                    ScanLog.strategy_type == "scalping",
                    ScanLog.trading_mode == self._trading_mode,
                )
                .order_by(ScanLog.scanned_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()

    async def start(self) -> None:
        """엔진 시작"""
        self._is_running = True
        logger.info("엔진 시작", strategy_type=self._strategy_type, label="스캘핑")

        await self._init_kis()
        await self._load_config()
        try:
            await verify_today_trades(self._db, self._kis_stock, self._trading_mode)
            if self._exit_manager:
                await self._exit_manager.restore_state(self._db, self._strategy_type, self._trading_mode)
        except Exception as e:
            logger.error("시작 시 검증 실패 (엔진은 계속 실행)", error=str(e), strategy=self._strategy_type)

        # 기존 구독 종목의 과거 분봉 사전 로드 (재기동 시 즉시 지표 계산 가능)
        await self._preload_candles()

        # 장중 재시작 시 당일 시가 복원 (시가 하회 필터 정상화)
        await self._restore_daily_open_price()

        # 전일 이전 매수 잔여분(intraday carry-over) 강제 청산
        await self._force_close_carryover_holdings()

        # Phase 1: tick evaluator 전일 종가/일평균 거래량 seed (기존 candidate)
        if self._tick_evaluator and self._candles:
            for code in list(self._candles.keys()):
                await self._seed_tick_evaluator(code)

        try:
            await self._redis.xgroup_create(STREAM_KEY, CONSUMER_GROUP, id="0", mkstream=True)
        except Exception:
            pass

        # Phase 1: 호가 불균형 신호용 REST 폴링 백그라운드 태스크
        if self._tick_evaluator and self._kis_stock:
            asyncio.create_task(self._poll_asking_prices(), name="scalping-asking-poll")

        _last_holding_check: float = 0.0
        while self._is_running:
            try:
                # 비영업일 또는 장외 시간 → 다음 장 시작까지 sleep
                from app.common.market.timezone import now_kst as _now_kst

                _now = _now_kst()
                _now_min = _now.hour * 60 + _now.minute
                _market_open = MARKET_OPEN_HOUR * 60 + MARKET_OPEN_MIN
                _market_close = MARKET_CLOSE_EXIT_HOUR * 60 + MARKET_CLOSE_EXIT_MIN
                if not is_kr_business_day(_now) or _now_min < _market_open or _now_min >= _market_close:
                    # 장 외 진입 직전 — 잔여 보유 종목 강제 청산 (어제 종가 근처 매수분 포함)
                    try:
                        await self._force_close_all_if_market_closed()
                    except Exception as e:
                        logger.error("장외 강제 청산 실패", error=str(e), strategy=self._strategy_type)

                    from app.common.market.hours import seconds_until_kst

                    wait = seconds_until_kst(MARKET_OPEN_HOUR, MARKET_OPEN_MIN)
                    logger.info(
                        "장외 시간, 다음 장까지 대기", strategy=self._strategy_type, wait_minutes=round(wait / 60)
                    )
                    await asyncio.sleep(wait)
                    continue

                # 장마감 시 전 보유 종목 일괄 청산 (틱 미수신 대비)
                await self._force_close_all_if_market_closed()

                # 보유 종목 청산 체크 (30초마다, 틱 미수신 종목 대비)
                now_mono = time.monotonic()
                if now_mono - _last_holding_check >= HOLDING_CHECK_INTERVAL_SEC:
                    _last_holding_check = now_mono  # 에러 시에도 갱신 (무한 루프 방지)
                    try:
                        await self._check_held_positions()
                    except Exception as e:
                        logger.error("보유종목 주기 체크 실패", error=str(e), strategy=self._strategy_type)

                messages = await self._redis.xreadgroup(
                    CONSUMER_GROUP,
                    CONSUMER_NAME,
                    {STREAM_KEY: ">"},
                    count=10,
                    block=1000,
                )

                # 종목별로 그룹화하여 병렬 처리
                stock_batches: dict[str, list[tuple[bytes, dict]]] = {}
                for stream, entries in messages:
                    for msg_id, data in entries:
                        sc = data.get(b"stock_code", b"").decode()
                        stock_batches.setdefault(sc, []).append((msg_id, data))

                async def _process_stock_batch(ticks: list[tuple[bytes, dict]]) -> None:
                    sc = ticks[0][1].get(b"stock_code", b"").decode()
                    if sc not in self._stock_locks:
                        self._stock_locks[sc] = asyncio.Lock()
                    async with self._stock_locks[sc]:
                        for mid, d in ticks:
                            try:
                                await self._process_tick(d)
                            except Exception as e:
                                logger.error("틱 처리 오류", stock_code=sc, error=str(e), strategy=self._strategy_type)
                            await self._redis.xack(STREAM_KEY, CONSUMER_GROUP, mid)

                if stock_batches:
                    await asyncio.gather(
                        *[_process_stock_batch(ticks) for ticks in stock_batches.values()], return_exceptions=True
                    )
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("Trading Engine 오류", error=str(e), strategy=self._strategy_type)
                await asyncio.sleep(1)

        logger.info("엔진 종료", strategy_type=self._strategy_type, label="스캘핑")

    async def _check_held_positions(self) -> None:
        """보유 종목의 청산 조건을 틱 없이도 주기적으로 체크.

        스크리너에서 종목이 빠져 틱이 안 들어와도 시간초과/손절이 작동하도록 보장.
        """
        if not self._exit_manager:
            return
        now_kst = datetime.now(KST)
        if not self._can_check_exit_now(now_kst):
            return

        holdings = await self._portfolio.get_holdings()
        if not holdings:
            return

        now_mono = time.monotonic()
        for h in holdings:
            if self._is_sell_pending(h.stock_code):
                continue
            if self._is_exit_retry_blocked(h.stock_code, now_mono):
                continue
            if not self._begin_exit_processing(h.stock_code):
                continue
            try:
                from app.common.stock.code import kis_query_code

                current_price = 0
                for qc in kis_query_code(h.stock_code):
                    price_data = await self._kis_stock.get_price(qc)
                    if price_data.current_price > 0:
                        current_price = price_data.current_price
                        break
                if current_price <= 0:
                    continue

                # 트레일링 갱신
                self._exit_manager.update_trailing(h.stock_code, float(current_price))

                # ATR 계산 (캔들이 있으면 사용, 없으면 0)
                atr_value = 0.0
                agg = self._candles.get(h.stock_code)
                if agg and len(agg.get_closes()) >= MIN_CANDLES_FOR_EVAL:
                    atr_indicator = AtrIndicator(period=ATR_PERIOD)
                    atr_data = atr_indicator.calculate(
                        agg.get_closes(),
                        highs=agg.get_highs(),
                        lows=agg.get_lows(),
                    )
                    atr_value = atr_data.get("atr", 0) or 0

                exit_signal = self._exit_manager.check_exit(
                    h.stock_code,
                    float(current_price),
                    float(h.average_buy_price),
                    atr_value,
                    h.quantity,
                )
                if exit_signal:
                    logger.info(
                        "보유종목 청산 (주기 체크)",
                        stock_code=h.stock_code,
                        reason=exit_signal.reason,
                        price=current_price,
                        strategy=self._strategy_type,
                    )
                    await self._execute_exit(h, current_price, exit_signal)
            except Exception as e:
                self._schedule_exit_retry(h.stock_code, str(e))
                logger.error(
                    "보유종목 청산 체크 실패",
                    stock_code=h.stock_code,
                    error=str(e),
                    strategy=self._strategy_type,
                )
            finally:
                self._end_exit_processing(h.stock_code)

    async def _force_close_carryover_holdings(self) -> None:
        """엔진 시작 시 어제 이전 매수 잔여분 강제 청산.

        scalping 은 당일 청산이 원칙. created_at.date() < today 인 보유는 비정상
        carry-over 로 간주하고 `_force_close_all_if_market_closed` 경로를 통해 정리.
        장 시작 전 호출되면 `_schedule_exit_retry` 가 다음 거래 시점까지 대기.
        """
        try:
            holdings = await self._portfolio.get_holdings()
            today = datetime.now(KST).date()
            carryover = [h for h in holdings if h.created_at and h.created_at.astimezone(KST).date() < today]
            if not carryover:
                return
            logger.warning(
                "스캘핑 전일 잔여 보유 감지 — 강제 청산",
                stocks=[h.stock_code for h in carryover],
                count=len(carryover),
                strategy=self._strategy_type,
            )
            await self._force_close_all_if_market_closed()
        except Exception as e:
            logger.error("전일 잔여 보유 강제 청산 실패", error=str(e), strategy=self._strategy_type)

    async def _force_close_all_if_market_closed(self) -> None:
        """장 외(장마감 후 / 장시작 전 / 휴장) 에 보유 종목이 있으면 전량 시장가 청산.

        장중(09:00~15:20)에 호출되면 no-op. 장외에서는 어제 매수 후 청산 못 한
        잔여분까지 포함해 정리를 시도한다. 장 시작 전에는 `_execute_sell` 이
        '장종료' 거절을 받으면 `_schedule_exit_retry` 로 다음 장 시작까지 대기.
        """
        now_kst = datetime.now(KST)
        open_time = MARKET_OPEN_HOUR * 60 + MARKET_OPEN_MIN
        close_time = MARKET_CLOSE_EXIT_HOUR * 60 + MARKET_CLOSE_EXIT_MIN
        current_time = now_kst.hour * 60 + now_kst.minute

        # 장중(09:00 ~ 15:20) 에는 개별 exit 규칙이 처리 — force close 건너뜀
        if is_kr_business_day(now_kst) and open_time <= current_time < close_time:
            return

        holdings = await self._portfolio.get_holdings()
        if not holdings:
            return

        for h in holdings:
            try:
                if self._is_exit_retry_blocked(h.stock_code, time.monotonic()):
                    continue
                stock_name = await resolve_stock_name(self._db, h.stock_code, self._kis_stock)
                logger.warning(
                    "장마감 일괄 청산",
                    stock_code=h.stock_code,
                    stock_name=stock_name,
                    quantity=h.quantity,
                    strategy=self._strategy_type,
                )
                trade = await self._execute_sell(
                    h.stock_code,
                    h.quantity,
                    0,
                    estimated_price=h.average_buy_price,
                    stock_name=stock_name,
                    trade_reason="market_close",
                )
                if trade.status in ("filled", "simulated"):
                    self._clear_exit_retry(h.stock_code)
                    self._mark_sell_pending(h.stock_code)
                    if self._capital_manager:
                        self._capital_manager.release(self._strategy_type, trade.price * trade.quantity)
                elif trade.status == "rejected":
                    err = trade.error_message or ""
                    if "장종료" in err or "장마감" in err:
                        # 장 종료: 다음 거래 가능 시간까지 대기
                        from app.common.market.hours import get_schedule

                        schedule = get_schedule(self._trading_mode)
                        now = datetime.now(KST)
                        next_open = schedule.next_tradable_time(now)
                        wait_sec = max(
                            600,
                            int((next_open - now).total_seconds()),
                        )
                        self._schedule_exit_retry(
                            h.stock_code,
                            f"장종료 — 다음 거래({next_open.strftime('%m/%d %H:%M')}) 대기",
                            delay_sec=wait_sec,
                        )
                        logger.info(
                            "장종료 청산 대기 → 다음 거래 가능 시간에 재시도",
                            stock_code=h.stock_code,
                            mode=self._trading_mode,
                            next_retry=next_open.strftime("%m/%d %H:%M"),
                            strategy=self._strategy_type,
                        )
                    else:
                        self._schedule_exit_retry(
                            h.stock_code,
                            err or "market_close_rejected",
                        )
                        logger.warning(
                            "장마감 청산 거부",
                            stock_code=h.stock_code,
                            error=err,
                            strategy=self._strategy_type,
                        )
            except Exception as e:
                self._schedule_exit_retry(h.stock_code, str(e))
                logger.error(
                    "장마감 청산 실패",
                    stock_code=h.stock_code,
                    error=str(e),
                    strategy=self._strategy_type,
                )

    async def _process_tick(self, data: dict) -> None:
        """틱 데이터 → 1분봉 캔들 변환 → 청산 체크 → 매매 판단 → 주문 실행"""
        stock_code = data.get("stock_code", "")
        current_price = int(data.get("current_price", 0))
        accumulated_volume = int(data.get("accumulated_volume", 0))

        if not stock_code or current_price <= 0:
            return

        # Phase 2 — 틱 기반 평가 + paper/live 진입/청산
        if self._tick_evaluator is not None:
            try:
                self._tick_evaluator.on_tick(
                    stock_code,
                    {
                        "type": "tick",
                        "current_price": current_price,
                        "accumulated_volume": accumulated_volume,
                        "accumulated_trade_value": int(data.get("accumulated_trade_value", 0) or 0),
                        "volume": int(data.get("volume", 0) or 0),
                        "execution_strength": float(data.get("execution_strength", 0.0) or 0.0),
                        "trade_sign": data.get("trade_sign", "") or "",
                    },
                )

                # 틱 진입 보유 종목 exit 체크 (paper/live 모드)
                if self._tick_exit_rules is not None:
                    tick_exit = self._tick_exit_rules.check_exit(stock_code, float(current_price))
                    if tick_exit is not None:
                        holding = await self._portfolio.get_holding(stock_code)
                        if holding and not self._is_sell_pending(stock_code):
                            from app.worker.trading.strategy.scalping.exit_manager import ExitSignal

                            exit_signal = ExitSignal(
                                stock_code=stock_code,
                                reason=tick_exit.reason,
                                sell_ratio=tick_exit.sell_ratio,
                                current_price=tick_exit.current_price,
                                target_price=tick_exit.target_price,
                            )
                            await self._execute_exit(holding, float(current_price), exit_signal)
                            self._tick_exit_rules.unregister(stock_code)
                            if "stop_loss" in tick_exit.reason:
                                self._tick_circuit_breaker.record_loss()

                # 신호 평가
                event = self._tick_evaluator.evaluate(stock_code)
                if event is not None:
                    self._tick_shadow_signal_count += 1
                    self._tick_evaluator.record_shadow_signal(event)

                    # paper/live 모드: 실제 매수
                    if self._tick_entry_executor is not None:
                        await self._tick_entry_executor.try_enter(
                            event,
                            portfolio=self._portfolio,
                            order_gateway=self._order_gateway,
                            capital_manager=self._capital_manager,
                            strategy_type=self._strategy_type,
                            db=self._db,
                        )
            except Exception as e:
                logger.debug("tick 평가/진입 실패", stock_code=stock_code, error=str(e))

        # 주기적 상태 로그 (60초마다)
        self._tick_count += 1
        now_mono = time.monotonic()
        if now_mono - self._last_status_log >= 60:
            candle_counts = {code: len(agg.get_closes()) for code, agg in self._candles.items()}
            holdings_count = await self._portfolio.get_holdings_count()
            logger.info(
                "스캘핑 상태",
                ticks_processed=self._tick_count,
                stocks_tracking=len(self._candles),
                candles=candle_counts,
                holdings=holdings_count,
                signals=self._signal_count,
                quality_blocked=self._quality_block_count,
                block_reasons=self._quality_block_reasons or None,
                tick_mode=self._tick_mode if self._tick_mode != "off" else None,
                tick_shadow_signals=self._tick_shadow_signal_count if self._tick_mode != "off" else None,
                tick_daily_entries=self._tick_circuit_breaker.daily_entries if self._tick_circuit_breaker else None,
                tick_daily_losses=self._tick_circuit_breaker.daily_losses if self._tick_circuit_breaker else None,
                strategy=self._strategy_type,
            )
            self._last_status_log = now_mono

        # 누적 거래량 → 구간 거래량 변환
        prev_acc = self._prev_acc_volume.get(stock_code, 0)
        if prev_acc > 0 and accumulated_volume >= prev_acc:
            interval_volume = accumulated_volume - prev_acc
        else:
            interval_volume = int(data.get("volume", 0))
        self._prev_acc_volume[stock_code] = accumulated_volume

        # 틱 → 1분봉 캔들 집계 (신규 종목은 과거 분봉 사전 로드)
        if stock_code not in self._candles:
            agg = CandleAggregator(max_candles=MAX_CANDLES_TRACKED)
            self._candles[stock_code] = agg
            if self._kis_stock:
                try:
                    from app.worker.trading.strategy.scalping.candle import Candle

                    minutes = await self._kis_stock.get_minute_chart(stock_code)
                    if not minutes:
                        logger.info(
                            "신규 종목 분봉 없음 (장 초반)",
                            stock_code=stock_code,
                            strategy=self._strategy_type,
                        )
                    if minutes:
                        candles = [
                            Candle(
                                timestamp=datetime.now(KST).replace(
                                    hour=int(m.time[:2]),
                                    minute=int(m.time[2:4]),
                                    second=0,
                                    microsecond=0,
                                ),
                                open=float(m.open_price),
                                high=float(m.high_price),
                                low=float(m.low_price),
                                close=float(m.close_price),
                                volume=m.volume,
                            )
                            for m in reversed(minutes)
                            if len(m.time) >= 4
                        ]
                        if candles:
                            agg.preload(candles)
                            logger.info(
                                "신규 종목 분봉 사전 로드",
                                stock_code=stock_code,
                                candles=len(candles),
                                strategy=self._strategy_type,
                            )
                except Exception as e:
                    logger.warning(
                        "신규 종목 분봉 로드 실패",
                        stock_code=stock_code,
                        error=str(e),
                        strategy=self._strategy_type,
                    )
            # Phase 1: 신규 종목 → tick evaluator에 전일 종가 + 일평균 거래량 seed
            await self._seed_tick_evaluator(stock_code)
        agg = self._candles[stock_code]
        agg.update(float(current_price), interval_volume)

        # 0. 장마감 강제 청산 (KST 15:20 이후 모든 보유 종목 매도)
        holding = await self._portfolio.get_holding(stock_code)
        now_kst = datetime.now(KST)
        market_close_time = MARKET_CLOSE_EXIT_HOUR * 60 + MARKET_CLOSE_EXIT_MIN
        current_time = now_kst.hour * 60 + now_kst.minute
        if holding and current_time >= market_close_time:
            if self._is_sell_pending(stock_code):
                return
            if self._is_exit_retry_blocked(stock_code, time.monotonic()):
                return
            s_name = await resolve_stock_name(self._db, stock_code, self._kis_stock)
            logger.info(
                "장마감 강제 청산",
                stock_code=stock_code,
                stock_name=s_name,
                strategy=self._strategy_type,
            )
            trade = await self._execute_sell(
                stock_code,
                holding.quantity,
                0,
                estimated_price=current_price,
                stock_name=s_name,
                trade_reason="market_close",
            )
            if trade.status in ("filled", "simulated"):
                self._clear_exit_retry(stock_code)
                self._mark_sell_pending(stock_code)
                if self._capital_manager:
                    self._capital_manager.release(self._strategy_type, trade.price * trade.quantity)
            elif trade.status == "rejected":
                self._schedule_exit_retry(stock_code, trade.error_message or "market_close_rejected")
            return

        # 1. 보유 종목 청산 체크 (AI 호출 없이 즉시, 틱 기반 — 빠른 손절 위해)
        if holding and self._exit_manager and self._can_check_exit_now(now_kst):
            if self._is_sell_pending(stock_code):
                return
            if self._is_exit_retry_blocked(stock_code, time.monotonic()):
                return
            if not self._begin_exit_processing(stock_code):
                return
            try:
                atr_value = 0.0
                closes = agg.get_closes()
                highs = agg.get_highs()
                lows = agg.get_lows()
                if len(closes) >= MIN_CANDLES_FOR_EVAL:
                    atr_indicator = AtrIndicator(period=ATR_PERIOD)
                    atr_data = atr_indicator.calculate(closes, highs=highs, lows=lows)
                    atr_value = atr_data.get("atr", 0) or 0

                self._exit_manager.update_trailing(stock_code, current_price)

                exit_signal = self._exit_manager.check_exit(
                    stock_code,
                    current_price,
                    float(holding.average_buy_price),
                    atr_value,
                    holding.quantity,
                )
                if exit_signal:
                    try:
                        await self._execute_exit(holding, current_price, exit_signal)
                    except Exception as e:
                        self._schedule_exit_retry(stock_code, str(e))
                        logger.error(
                            "틱 기반 청산 실패",
                            stock_code=stock_code,
                            error=str(e),
                            strategy=self._strategy_type,
                        )
                    return
            finally:
                self._end_exit_processing(stock_code)

        # 이미 보유 중인 종목은 신규 진입 평가 스킵
        if holding:
            return

        # paper/live tick 모드에서는 기존 1분봉 진입 비활성화 — 틱 신호만 사용
        if self._tick_mode in ("paper", "live"):
            return

        # 2. 장 운영 시간 외 신규 진입 차단
        market_open_time = 9 * 60 + MARKET_OPEN_BUFFER_MIN  # 09:30
        market_close_time_min = MARKET_CLOSE_EXIT_HOUR * 60 + MARKET_CLOSE_EXIT_MIN  # 15:20
        current_min = now_kst.hour * 60 + now_kst.minute
        if current_min < market_open_time or current_min >= market_close_time_min:
            return
        # 3. 쿨다운 + 최소 캔들 수 체크
        now_ts = time.monotonic()
        last_call = self._last_eval.get(stock_code, 0.0)
        if now_ts - last_call < EVAL_COOLDOWN_SEC:
            return
        can_open, blocked_reason = self._can_open_position(stock_code)
        if not can_open:
            self._last_eval[stock_code] = now_ts  # 쿨다운 적용하여 로그 스팸 방지
            logger.debug("신규 진입 제한", stock_code=stock_code, reason=blocked_reason)
            return

        # 4. 1분봉 기반 전략 평가
        closes = agg.get_closes()
        if len(closes) < self._entry_min_candles:
            return  # 전략 설정 기준 최소 1분봉 데이터 필요

        recent_result = await self._db.execute(
            select(TradeModel)
            .where(
                TradeModel.stock_code == stock_code,
                TradeModel.status == "filled",
                TradeModel.trading_mode == self._trading_mode,
            )
            .order_by(TradeModel.created_at.desc())
            .limit(5)
        )
        recent_trades_list = [
            {
                "side": t.side,
                "price": t.price,
                "quantity": t.quantity,
                "time": t.created_at.isoformat() if t.created_at else "",
            }
            for t in recent_result.scalars().all()
        ]

        candle_data = {
            "volumes": agg.get_volumes(),
            "highs": agg.get_highs(),
            "lows": agg.get_lows(),
            "recent_trades": recent_trades_list,
            "intraday_vwap": agg.get_intraday_vwap(),
            **data,
        }
        # 1단계: 기술지표 신호 검출 (AI 호출 없음)
        signal = await self._strategy.detect(stock_code, candle_data, closes)
        self._last_eval[stock_code] = time.monotonic()

        if not signal:
            return

        self._signal_count += 1
        # 콜렉터가 candidate 기록 시 생성한 pipeline_id를 Redis에서 조회
        # 없으면 (candidate 없이 signal이 먼저 발생한 경우) 직접 생성
        from uuid import uuid4

        pipe_id = await self._redis.get(f"pipeline:scalping:{stock_code}")
        if not pipe_id:
            pipe_id = str(uuid4())
            await self._redis.set(f"pipeline:scalping:{stock_code}", pipe_id, ex=1800)
        recent_scan = None
        try:
            recent_scan = await self._get_latest_scan_log()
            if recent_scan:
                await record_scan_detail(
                    self._db,
                    scan_log_id=recent_scan.id,
                    stock_code=stock_code,
                    stock_name="",
                    phase="signal",
                    signals=signal.signal_names,
                    score=signal.confidence * 100,
                    detail=signal.reason,
                    trading_mode=self._trading_mode,
                    price_at_event=current_price,
                    strategy_type=self._strategy_type,
                    context=signal.indicators,
                    pipeline_id=pipe_id,
                )
                await self._safe_commit()
        except Exception:
            await self._safe_rollback()
            logger.warning(
                "scan_detail 기록 실패 (signal)",
                stock_code=stock_code,
                exc_info=True,
                strategy=self._strategy_type,
            )

        if signal.action != "buy":
            await self._redis.delete(f"pipeline:scalping:{stock_code}")
            return

        # 2단계: 레짐 필터 (추세장 억제 + 갭하락 억제 — API 비용 없이 조기 탈락)
        regime_pass, regime_reason = await self._check_regime(stock_code, current_price)
        if not regime_pass:
            logger.info(
                "레짐 필터 차단",
                stock_code=stock_code,
                reason=regime_reason,
                strategy=self._strategy_type,
            )
            try:
                if recent_scan:
                    await record_scan_detail(
                        self._db,
                        scan_log_id=recent_scan.id,
                        stock_code=stock_code,
                        stock_name="",
                        phase="regime_block",
                        signals=signal.signal_names,
                        block_reason=regime_reason,
                        score=signal.confidence * 100,
                        detail=signal.reason,
                        trading_mode=self._trading_mode,
                        price_at_event=current_price,
                        strategy_type=self._strategy_type,
                        context=signal.indicators,
                        pipeline_id=pipe_id,
                    )
                    await self._safe_commit()
            except Exception:
                await self._safe_rollback()
                logger.warning(
                    "scan_detail 기록 실패 (regime_block)",
                    stock_code=stock_code,
                    exc_info=True,
                    strategy=self._strategy_type,
                )
            await self._redis.delete(f"pipeline:scalping:{stock_code}")
            return

        # 3단계: 품질 필터 (AI 호출 전 — 부적격 종목 조기 탈락으로 API 비용 절감)
        passed_quality, quality_reason = await self._entry_quality_check(stock_code, current_price)
        if not passed_quality:
            self._quality_block_count += 1
            short_reason = quality_reason.split("(")[0].strip() if quality_reason else "unknown"
            self._quality_block_reasons[short_reason] = self._quality_block_reasons.get(short_reason, 0) + 1

            try:
                if recent_scan:
                    await record_scan_detail(
                        self._db,
                        scan_log_id=recent_scan.id,
                        stock_code=stock_code,
                        stock_name="",
                        phase="quality_block",
                        signals=signal.signal_names,
                        block_reason=quality_reason,
                        score=signal.confidence * 100,
                        detail=signal.reason,
                        trading_mode=self._trading_mode,
                        price_at_event=current_price,
                        strategy_type=self._strategy_type,
                        context=signal.indicators,
                        pipeline_id=pipe_id,
                    )
                    await self._safe_commit()
            except Exception:
                await self._safe_rollback()
                logger.warning(
                    "scan_detail 기록 실패 (quality_block)",
                    stock_code=stock_code,
                    exc_info=True,
                    strategy=self._strategy_type,
                )

            logger.info(
                "스캘핑 진입 품질 차단",
                stock_code=stock_code,
                reason=quality_reason,
                strategy=self._strategy_type,
            )
            await self._redis.delete(f"pipeline:scalping:{stock_code}")
            return

        try:
            if recent_scan:
                await record_scan_detail(
                    self._db,
                    scan_log_id=recent_scan.id,
                    stock_code=stock_code,
                    stock_name="",
                    phase="quality_pass",
                    signals=signal.signal_names,
                    score=signal.confidence * 100,
                    detail=signal.reason,
                    trading_mode=self._trading_mode,
                    price_at_event=current_price,
                    strategy_type=self._strategy_type,
                    context=signal.indicators,
                    pipeline_id=pipe_id,
                )
                await self._safe_commit()
        except Exception:
            await self._safe_rollback()
            logger.warning(
                "scan_detail 기록 실패 (quality_pass)",
                stock_code=stock_code,
                exc_info=True,
                strategy=self._strategy_type,
            )

        # 4단계: AI 최종 게이트 (품질 통과 종목만 호출 — API 비용 최소화)
        ai_result = await self._ai_advisor.safe_advise(
            stock_code=stock_code,
            indicators=signal.indicators,
            recent_trades=candle_data.get("recent_trades"),
        )

        # 차단 조건: hold 또는 반대 방향 고확신(≥0.7)
        ai_blocked = ai_result.decision == "hold" or (
            ai_result.decision != "buy" and ai_result.confidence >= AI_BLOCK_MIN_CONFIDENCE
        )
        if ai_blocked:
            logger.info(
                "AI 최종 게이트 차단",
                stock_code=stock_code,
                ai_decision=ai_result.decision,
                confidence=ai_result.confidence,
                reason=ai_result.reasoning,
                strategy=self._strategy_type,
            )
            try:
                if recent_scan:
                    await record_scan_detail(
                        self._db,
                        scan_log_id=recent_scan.id,
                        stock_code=stock_code,
                        stock_name="",
                        phase="ai_block",
                        signals=signal.signal_names,
                        block_reason=ai_result.reasoning,
                        score=ai_result.confidence * 100,
                        detail=ai_result.reasoning,
                        trading_mode=self._trading_mode,
                        price_at_event=current_price,
                        strategy_type=self._strategy_type,
                        context=signal.indicators,
                        pipeline_id=pipe_id,
                    )
                    await self._safe_commit()
            except Exception:
                await self._safe_rollback()
                logger.warning(
                    "scan_detail 기록 실패 (ai_block)",
                    stock_code=stock_code,
                    exc_info=True,
                    strategy=self._strategy_type,
                )
            await self._redis.delete(f"pipeline:scalping:{stock_code}")
            return

        try:
            if recent_scan:
                await record_scan_detail(
                    self._db,
                    scan_log_id=recent_scan.id,
                    stock_code=stock_code,
                    stock_name="",
                    phase="ai_pass",
                    signals=signal.signal_names,
                    score=ai_result.confidence * 100,
                    detail=ai_result.reasoning,
                    trading_mode=self._trading_mode,
                    price_at_event=current_price,
                    strategy_type=self._strategy_type,
                    context=signal.indicators,
                    pipeline_id=pipe_id,
                )
                await self._safe_commit()
        except Exception:
            await self._safe_rollback()
            logger.warning(
                "scan_detail 기록 실패 (ai_pass)",
                stock_code=stock_code,
                exc_info=True,
                strategy=self._strategy_type,
            )

        # AI 판단 결과 DB 저장
        ai_decision = AiDecision(
            stock_code=stock_code,
            strategy_type=self._strategy_type,
            decision=ai_result.decision,
            confidence=ai_result.confidence,
            indicator_snapshot=signal.indicators if signal.indicators else {},
            prompt_text=json.dumps(signal.indicators, ensure_ascii=False, default=str)[:2000]
            if signal.indicators
            else "",
            response_text=ai_result.reasoning if ai_result.reasoning else "",
            provider=settings.ai_provider,
            model=settings.ai_model,
            token_usage_input=0,
            token_usage_output=0,
            cost_usd=0,
            decided_at=datetime.now(timezone.utc),
            trading_mode=self._trading_mode,
        )
        self._db.add(ai_decision)
        await self._safe_commit()
        async with self._db_lock:
            await self._db.refresh(ai_decision)
        logger.info(
            "AI 판단 결과 저장",
            stock_code=stock_code,
            action=ai_result.decision,
            confidence=ai_result.confidence,
            strategy=self._strategy_type,
        )

        # 5. 리스크 검증 및 수량 계산
        # 신호 개수(signal_count) 기반 3-tier 포지션 사이징
        signal_count = len(signal.signal_names) if signal.signal_names else 1
        if signal_count >= 4:
            position_ratio = self._ps_max_ratio
            ps_tier = "large"
        elif signal_count >= 2:
            position_ratio = self._ps_base_ratio
            ps_tier = "base"
        else:
            position_ratio = self._ps_min_ratio
            ps_tier = "small"
        logger.info(
            "포지션 사이징",
            tier=ps_tier,
            ratio=position_ratio,
            score=signal_count,
            stock_code=stock_code,
            strategy=self._strategy_type,
        )

        if self._capital_manager:
            quantity = self._capital_manager.calculate_quantity(
                self._strategy_type,
                current_price,
                position_ratio,
            )
            if quantity == 0:
                logger.info("가용자금 부족으로 매수 스킵", stock_code=stock_code, strategy=self._strategy_type)
                return
            total_asset = await self._portfolio.get_total_asset()
        else:
            total_asset = await self._portfolio.get_total_asset()
            if total_asset <= 0:
                total_asset = DEFAULT_INITIAL_CAPITAL
            max_invest_per_trade = int(total_asset * position_ratio)
            quantity = max(1, max_invest_per_trade // current_price)
        order_amount = current_price * quantity

        if self._capital_manager:
            risk_total_asset = self._capital_manager.get_allocated_capital(self._strategy_type)
        else:
            risk_total_asset = total_asset

        current_holding_count = await self._portfolio.get_holdings_count()
        is_ok, reason = self._risk_manager.check_can_trade(
            stock_code,
            order_amount,
            risk_total_asset,
            current_holding_count,
        )
        if not is_ok:
            logger.warning(
                "리스크 한도로 거래 거부",
                stock_code=stock_code,
                reason=reason,
                strategy=self._strategy_type,
            )
            try:
                if recent_scan:
                    await record_scan_detail(
                        self._db,
                        scan_log_id=recent_scan.id,
                        stock_code=stock_code,
                        stock_name="",
                        phase="risk_block",
                        block_reason=reason,
                        score=signal.confidence,
                        detail=reason[:200],
                        price_at_event=current_price,
                        context=signal.indicators,
                        pipeline_id=pipe_id,
                        strategy_type=self._strategy_type,
                        trading_mode=self._trading_mode,
                    )
                    await self._safe_commit()
            except Exception:
                pass
            await self._redis.delete(f"pipeline:scalping:{stock_code}")
            return

        # 6. 주문 실행 — buy 신호만 처리 (미보유 상태이므로 sell은 무시)
        if signal.action != "buy":
            logger.debug("미보유 종목 sell 신호 무시", stock_code=stock_code)
            return

        try:
            stock_name = await resolve_stock_name(self._db, stock_code, self._kis_stock)
            buy_reason = ", ".join(signal.signal_names)[:64] if signal.signal_names else "signal"
            trade = await self._execute_buy(
                stock_code,
                quantity,
                current_price,
                ai_decision_id=ai_decision.id,
                estimated_price=current_price,
                stock_name=stock_name,
                trade_reason=buy_reason,
            )
            if trade.status in ("filled", "simulated"):
                await self._portfolio.update_after_buy(stock_code, trade.stock_name, trade.quantity, trade.price)
                if self._capital_manager:
                    self._capital_manager.reserve(self._strategy_type, trade.price * trade.quantity)
                self._risk_manager.record_trade(stock_code, trade.total_amount, total_asset=risk_total_asset)
                self._record_successful_entry(stock_code)
                if self._exit_manager:
                    self._exit_manager.record_entry(stock_code)
            elif trade.status == "rejected":
                if self._is_non_tradable_order_error(trade.error_message or ""):
                    self._block_entry_stock(stock_code, trade.error_message or "매매불가 종목")
                logger.warning(
                    "스캘핑 매수 주문 거부",
                    stock_code=stock_code,
                    error=trade.error_message,
                    strategy=self._strategy_type,
                )
        except Exception as e:
            if self._is_non_tradable_order_error(str(e)):
                self._block_entry_stock(stock_code, str(e))
            logger.error("주문 실행 중 오류", stock_code=stock_code, error=str(e), strategy=self._strategy_type)
            await self._safe_rollback()
        finally:
            await self._redis.delete(f"pipeline:scalping:{stock_code}")
