"""Trading Engine 메인 루프"""

import asyncio
import time
from datetime import datetime, timedelta, timezone

import redis.asyncio as aioredis
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.market.calendar import is_kr_business_day
from app.common.market.ticksize import krx_tick_size
from app.common.market.timezone import KST
from app.common.stock.resolver import resolve_stock_name
from app.domains.setting.repositories import SettingRepository
from app.worker.trading.core.constants import (
    SCALPING_FORCE_EXIT_HOUR,
    SCALPING_FORCE_EXIT_MIN,
)
from app.worker.trading.core.defaults import (
    HOLDING_CHECK_INTERVAL_SEC,
    MAX_CANDLES_TRACKED,
    SELL_SUCCESS_STATUSES,
    STREAM_KEY,
)
from app.worker.trading.core.engine_base import EngineBase
from app.worker.trading.executor.risk_manager import RiskManager, calculate_net_profit
from app.worker.trading.strategy._shared.candle import CandleAggregator

logger = structlog.get_logger()

CONSUMER_GROUP = "trading-engine"
CONSUMER_NAME = "engine-1"


def _consumer_ids_for(strategy_type: str) -> tuple[str, str]:
    """strategy_type별 Redis 컨슈머 (group, name) — 전략별 suffix로 격리한다.
    같은 stream(stream:market:tick)을 여러 tick 엔진이 동일 (group,name)으로 읽으면
    틱이 무작위 분할돼 둘 다 오작동하므로, strategy_type 단위로 컨슈머 그룹을 분리한다."""
    return f"{CONSUMER_GROUP}-{strategy_type}", f"{CONSUMER_NAME}-{strategy_type}"


MARKET_OPEN_HOUR = 9
MARKET_OPEN_MIN = 0
EXIT_RETRY_COOLDOWN_SEC = 30  # 일시적 장애(rate limit/예외)용 재시도 주기. 장종료 분기는 별도 긴 delay 사용


class TickEngine(EngineBase):
    """실시간 틱·호가 기반 매매 엔진 (공유 틱 레이어).

    여러 틱 전략(현재 scalping_vwap)이 공유한다. strategy_type·진입/청산 파라미터는
    config로 주입되며, 전략 고유의 진입 조건은 TickEventEvaluator의 entry_mode로 구성한다.
    전략별 얇은 서브클래스는 DEFAULT_STRATEGY_TYPE 만 지정하면 된다(config에 strategy_type이
    있으면 그쪽이 우선이라 사실상 폴백 식별자).
    """

    # config에 strategy_type 이 없을 때 사용할 폴백 식별자. 서브클래스에서 override.
    DEFAULT_STRATEGY_TYPE = "default"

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
            default_strategy_type=self.DEFAULT_STRATEGY_TYPE,
        )

        # Redis 컨슈머 그룹/이름 — strategy_type별 분리. 여러 tick 엔진이 같은
        # stream:market:tick 을 동일 (group,name)으로 xreadgroup 하면 틱이 무작위
        # 분할돼 둘 다 오작동 → strategy_type suffix로 격리.
        self._consumer_group, self._consumer_name = _consumer_ids_for(self._strategy_type)

        # AI
        self._ai_advisor = None  # _load_config에서 전략 타입에 맞게 생성

        # 설정 기반 모듈 (start에서 로드)
        self._strategy = None
        self._risk_manager = None
        self._active_config: dict = strategy_config or {}

        # 종목별 1분봉 캔들 어그리게이터
        self._candles: dict[str, CandleAggregator] = {}

        # position_sizing 기본값 (_load_config에서 덮어씀)
        self._parse_common_position_sizing(None)

        # 틱 기반 진입/청산 모듈 (항상 활성)
        from app.worker.trading.core.defaults import TICK_CB_REENTRY_COOLDOWN_SEC
        from app.worker.trading.strategy._shared.tick.circuit_breaker import TickCircuitBreaker
        from app.worker.trading.strategy._shared.tick.tick_entry import TickEntryExecutor
        from app.worker.trading.strategy._shared.tick.tick_evaluator import TickEventEvaluator
        from app.worker.trading.strategy._shared.tick.tick_exit_rules import TickExitRules

        self._tick_signal_count: int = 0
        self._tick_reject_cache: dict[str, int] = {}  # 파이프라인 기록 반복 방지
        self._tick_evaluator = TickEventEvaluator(min_signals=2)
        self._tick_exit_rules = TickExitRules()
        self._tick_circuit_breaker = TickCircuitBreaker(
            reentry_cooldown_sec=TICK_CB_REENTRY_COOLDOWN_SEC,
        )
        self._tick_entry_executor = TickEntryExecutor(
            exit_rules=self._tick_exit_rules,
            circuit_breaker=self._tick_circuit_breaker,
            position_ratio=0.33,
            redis=self._redis,
            get_latest_scan_log=self._get_latest_scan_log,
        )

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
        self._reentry_block_until: dict[str, datetime] = {}
        self._entry_blocked_stocks: dict[str, str] = {}
        self._exit_retry_after: dict[str, float] = {}
        self._exit_in_progress: set[str] = set()
        # _sell_pending 은 EngineBase 에서 초기화
        self._gap_down_blocked_stocks: set[str] = set()  # 갭하락 억제 종목 (일별 초기화)
        self._state_date: str = ""

        # 종목별 병렬 틱 처리를 위한 락
        self._stock_locks: dict[str, asyncio.Lock] = {}
        self._db_lock = asyncio.Lock()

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
            logger.info(
                "전략 설정 로드",
                type=config.get("strategy_type"),
                strategy=self._strategy_type,
            )
        else:
            self._active_config = {}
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

        # 틱 스크리닝 임계값 주입 (DB 설정 → tick_evaluator)
        screener_cfg = (config or {}).get("screener", {})
        tick_screening = (config or {}).get("tick_screening", {})
        # tick_screening 필드 우선, 없으면 screener 필드에서 폴백
        min_change_pct = tick_screening.get("min_change_pct") or screener_cfg.get("min_change_pct")
        max_change_pct = tick_screening.get("max_change_pct")
        min_exec_strength = tick_screening.get("min_exec_strength") or screener_cfg.get("min_exec_strength")
        min_volume_ratio = tick_screening.get("min_volume_ratio") or screener_cfg.get("min_volume_ratio")
        vwap_drop_block_pct = tick_screening.get("vwap_drop_block_pct")
        day_drop_from_high_pct = tick_screening.get("day_drop_from_high_pct")
        day_drop_from_open_pct = tick_screening.get("day_drop_from_open_pct")
        inactive_prev_day_ratio = tick_screening.get("inactive_prev_day_ratio")
        max_pullback_attempts_per_wave = tick_screening.get("max_pullback_attempts_per_wave")
        min_day_high_change_pct = tick_screening.get("min_day_high_change_pct")
        min_5m_up_candles = tick_screening.get("min_5m_up_candles")
        require_5m_rising_close = tick_screening.get("require_5m_rising_close")
        min_tick_rate_per_min = tick_screening.get("min_tick_rate_per_min")
        min_price = tick_screening.get("min_price") or screener_cfg.get("min_price")
        lunch_pause_start_hhmm = tick_screening.get("lunch_pause_start_hhmm")
        lunch_pause_end_hhmm = tick_screening.get("lunch_pause_end_hhmm")
        trend_gate_warmup_min = tick_screening.get("trend_gate_warmup_min")
        blacklist_ttl_min = tick_screening.get("blacklist_ttl_min")
        max_drop_from_high_single_pct = tick_screening.get("max_drop_from_high_single_pct")
        # 전략 고유 진입 파라미터 (기본 None → multi_signal 기본 동작)
        range_bottom_threshold = tick_screening.get("range_bottom_threshold")
        max_entry_hhmm = tick_screening.get("max_entry_hhmm")
        # entry_mode: "multi_signal"(기본, 레인지하단+확인신호) / "range_and_vwap"(레인지하단 AND VWAP근처)
        entry_mode = tick_screening.get("entry_mode")
        vwap_max_gap_pct = tick_screening.get("vwap_max_gap_pct")
        # bounce-confirmation: 신호 후 저점+pct 회복 확인 진입(칼날 회피). 0/미설정=비활성.
        bounce_confirm_pct = tick_screening.get("bounce_confirm_pct")
        bounce_confirm_window_sec = tick_screening.get("bounce_confirm_window_sec")
        bounce_min_recent_60s_pct = tick_screening.get("bounce_min_recent_60s_pct")
        self._tick_evaluator.configure_screening(
            min_change_pct=min_change_pct,
            max_change_pct=max_change_pct,
            min_exec_strength=min_exec_strength,
            min_volume_ratio=min_volume_ratio,
            vwap_drop_block_pct=vwap_drop_block_pct,
            day_drop_from_high_pct=day_drop_from_high_pct,
            day_drop_from_open_pct=day_drop_from_open_pct,
            inactive_prev_day_ratio=inactive_prev_day_ratio,
            max_pullback_attempts_per_wave=max_pullback_attempts_per_wave,
            min_day_high_change_pct=min_day_high_change_pct,
            min_5m_up_candles=min_5m_up_candles,
            require_5m_rising_close=require_5m_rising_close,
            min_tick_rate_per_min=min_tick_rate_per_min,
            min_price=min_price,
            lunch_pause_start_hhmm=lunch_pause_start_hhmm,
            lunch_pause_end_hhmm=lunch_pause_end_hhmm,
            trend_gate_warmup_min=trend_gate_warmup_min,
            blacklist_ttl_min=blacklist_ttl_min,
            max_drop_from_high_single_pct=max_drop_from_high_single_pct,
            range_bottom_threshold=range_bottom_threshold,
            max_entry_hhmm=max_entry_hhmm,
            entry_mode=entry_mode,
            vwap_max_gap_pct=vwap_max_gap_pct,
            bounce_confirm_pct=bounce_confirm_pct,
            bounce_confirm_window_sec=bounce_confirm_window_sec,
            bounce_min_recent_60s_pct=bounce_min_recent_60s_pct,
        )
        applied = {
            "min_change_pct": min_change_pct,
            "max_change_pct": max_change_pct,
            "min_exec_strength": min_exec_strength,
            "min_volume_ratio": min_volume_ratio,
            "vwap_drop_block_pct": vwap_drop_block_pct,
            "day_drop_from_high_pct": day_drop_from_high_pct,
            "day_drop_from_open_pct": day_drop_from_open_pct,
            "inactive_prev_day_ratio": inactive_prev_day_ratio,
            "max_pullback_attempts_per_wave": max_pullback_attempts_per_wave,
            "min_day_high_change_pct": min_day_high_change_pct,
            "min_5m_up_candles": min_5m_up_candles,
            "require_5m_rising_close": require_5m_rising_close,
            "min_tick_rate_per_min": min_tick_rate_per_min,
            "min_price": min_price,
            "lunch_pause_start_hhmm": lunch_pause_start_hhmm,
            "lunch_pause_end_hhmm": lunch_pause_end_hhmm,
            "trend_gate_warmup_min": trend_gate_warmup_min,
            "bounce_confirm_pct": bounce_confirm_pct,
            "bounce_confirm_window_sec": bounce_confirm_window_sec,
            "bounce_min_recent_60s_pct": bounce_min_recent_60s_pct,
        }
        if any(v is not None for v in applied.values()):
            logger.info("틱 스크리닝 임계값 적용", **{k: v for k, v in applied.items() if v is not None})

        # 종목별 연속 손절 단계별 cooldown 파라미터 + 1일 진입 횟수 cap + 일일 손실 cap + 매도 후 cooldown
        loss_streak_cooldown_min = tick_screening.get("loss_streak_cooldown_min")
        loss_streak_hard_limit = tick_screening.get("loss_streak_hard_limit")
        max_daily_entries_per_stock = (config or {}).get("max_daily_entries_per_stock")
        max_daily_losses_per_stock = tick_screening.get("max_daily_losses_per_stock")
        post_sell_cooldown_sec = tick_screening.get("post_sell_cooldown_sec")
        if any(
            v is not None
            for v in (
                loss_streak_cooldown_min,
                loss_streak_hard_limit,
                max_daily_entries_per_stock,
                max_daily_losses_per_stock,
                post_sell_cooldown_sec,
            )
        ):
            self._tick_circuit_breaker.configure(
                loss_streak_cooldown_min=loss_streak_cooldown_min,
                loss_streak_hard_limit=loss_streak_hard_limit,
                max_daily_entries_per_stock=max_daily_entries_per_stock,
                max_daily_losses_per_stock=max_daily_losses_per_stock,
                post_sell_cooldown_sec=post_sell_cooldown_sec,
            )
            logger.info(
                "종목 연속 손절·일일 손실 cap·post_sell_cooldown 적용",
                cooldown_min=loss_streak_cooldown_min,
                hard_limit=loss_streak_hard_limit,
                max_daily_entries_per_stock=max_daily_entries_per_stock,
                max_daily_losses_per_stock=max_daily_losses_per_stock,
                post_sell_cooldown_sec=post_sell_cooldown_sec,
            )

        # 틱 청산 규칙 주입 (DB tick_exit → TickExitRules)
        tick_exit_cfg = (config or {}).get("tick_exit", {})
        if tick_exit_cfg:
            signal_params: dict[str, dict] = {}
            for name, params in tick_exit_cfg.items():
                if name == "no_momentum_sec" or not isinstance(params, dict):
                    continue
                # DB는 UI 친화적 키(tp/sl/timeout), 내부는 tp_pct/sl_pct/timeout_sec 사용
                signal_params[name] = {
                    "tp_pct": float(params.get("tp", params.get("tp_pct", 0))),
                    "sl_pct": float(params.get("sl", params.get("sl_pct", 0))),
                    "timeout_sec": float(params.get("timeout", params.get("timeout_sec", 120))),
                }
            self._tick_exit_rules.configure(
                signal_params=signal_params or None,
                no_momentum_sec=tick_exit_cfg.get("no_momentum_sec"),
                no_momentum_min_loss_pct=tick_exit_cfg.get("no_momentum_min_loss_pct"),
                min_sl_ticks=tick_exit_cfg.get("min_sl_ticks"),
                be_plus_sec=tick_exit_cfg.get("be_plus_sec"),
                be_plus_pct=tick_exit_cfg.get("be_plus_pct"),
                trailing_stop_activation_pct=tick_exit_cfg.get("trailing_stop_activation_pct"),
                trailing_stop_drop_pct=tick_exit_cfg.get("trailing_stop_drop_pct"),
                trailing_stop_min_floor_pct=tick_exit_cfg.get("trailing_stop_min_floor_pct"),
            )
            if signal_params:
                logger.info(
                    "틱 청산 규칙 적용",
                    signals=list(signal_params.keys()),
                    no_momentum_sec=tick_exit_cfg.get("no_momentum_sec"),
                    no_momentum_min_loss_pct=tick_exit_cfg.get("no_momentum_min_loss_pct"),
                    min_sl_ticks=tick_exit_cfg.get("min_sl_ticks"),
                    be_plus_sec=tick_exit_cfg.get("be_plus_sec"),
                    be_plus_pct=tick_exit_cfg.get("be_plus_pct"),
                )

        # 당일 시가 캐시 (장중 재시작 복원 용)
        self._daily_open_cache: dict[str, float] = {}

    async def _execute_exit(self, holding, current_price: int, exit_signal) -> bool:
        """청산 실행. 성공 시 True 반환."""
        sell_qty = max(1, int(holding.quantity * exit_signal.sell_ratio))
        stock_name = await resolve_stock_name(self._db, holding.stock_code, self._kis_stock)
        # 지정가 매도 공격성 강화: SL·TP 발동 시 current_price - 1 tick 으로 매수호가 쪽 적극 체결.
        # 현재가 그대로 지정가는 호가 변동 시 미체결 → 가격 더 하락으로 실손 확대 가능.
        # 1틱 양보는 비용 대비 체결 확실성 크게 우위.
        tick = krx_tick_size(int(current_price))
        sell_limit = max(1, int(current_price) - tick) if current_price > 0 else 0
        trade = await self._execute_sell(
            holding.stock_code,
            sell_qty,
            sell_limit,
            estimated_price=int(current_price),
            stock_name=stock_name,
            trade_reason=exit_signal.reason[:64] if exit_signal.reason else "exit",
        )
        if trade.status in SELL_SUCCESS_STATUSES:
            self._clear_exit_retry(holding.stock_code)
            self._mark_sell_pending(holding.stock_code)
            if self._capital_manager:
                await self._capital_manager.release(self._strategy_type, trade.price * trade.quantity)
            # 전량 매도 시 DB holding 즉시 제거 (KIS sync 60초 대기 없이)
            if sell_qty >= holding.quantity:
                try:
                    await self._portfolio.update_after_sell(holding.stock_code, sell_qty, trade.price)
                except Exception:
                    pass  # KIS sync가 나중에 정리
            profit = calculate_net_profit(float(holding.average_buy_price), float(trade.price), trade.quantity)
            total_asset = await self._portfolio.get_total_asset()
            self._risk_manager.record_trade(holding.stock_code, trade.total_amount, profit, total_asset)
            self._record_exit_result(holding.stock_code, profit, exit_reason=exit_signal.reason)
            # 마하세븐 원칙: 일일 PnL 누적 (회로차단기에 기록)
            if self._tick_circuit_breaker:
                self._tick_circuit_breaker.record_pnl(profit)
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
        # scalping_vwap 강제 청산 시각(11:07) 이후엔 정상 exit 평가를 멈추고
        # _force_close_all_if_market_closed 가 잔여 보유분을 일괄 시장가로 정리한다.
        if not is_kr_business_day(now_kst):
            return False
        current_min = now_kst.hour * 60 + now_kst.minute
        market_open_min = MARKET_OPEN_HOUR * 60 + MARKET_OPEN_MIN
        force_exit_min = SCALPING_FORCE_EXIT_HOUR * 60 + SCALPING_FORCE_EXIT_MIN
        return market_open_min <= current_min < force_exit_min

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

    def _ensure_exit_registered(self, holding) -> bool:
        """holding에 대응하는 tick_exit_rules 엔트리가 없으면 momentum_breakout 으로 등록.

        엔진 재시작, 반복된 exit 실패로 unregister 된 고아 holding을 보호한다.
        재등록 시 True 반환. 이미 등록되어 있으면 buy_price 만 동기화 후 False.

        entry_time: 재등록 시점(now) 기준. holding.created_at(과거 매수 시각) 을
        쓰면 elapsed 가 처음부터 수백 초+ 로 계산되어 no_momentum/timeout 시간 기반
        exit 이 즉발하는 false-trigger 발생 (실제로 5/8 09:25 090710 5초 청산
        사건의 근본 원인). 재등록은 메모리 entry 가 누락된 보호 경로이므로
        elapsed 를 0 부터 다시 측정하는 것이 올바르다.

        buy_price 동기화: unconfirmed→filled 승격으로 holding.average_buy_price 가
        갱신되면 기존 entry 의 buy_price 도 따라 갱신되어야 SL/TP 정확도 보존.

        전략 격리: holding.average_buy_price 는 종목 전체 평단이라, 다른 전략이 먼저
        보유한 종목에 이 전략이 추가 매수하면 혼합 평단이 된다(2026-05-27 396500:
        breakout 50,190 + scalping 52,900 → 평단 51,816). 그 평단으로 buy_price 를
        덮으면 tick TP/SL 이 자기 진입가가 아닌 혼합 평단 기준으로 발동한다. 따라서
        holding 의 소유 전략이 이 전략과 다르면 평단 동기화·재등록을 하지 않고
        register_entry 시점의 자기 진입가를 신뢰한다(없으면 청산도 위임).
        """
        if not self._tick_exit_rules:
            return False
        is_own = getattr(holding, "strategy_type", None) == self._strategy_type
        if self._tick_exit_rules.has_entry(holding.stock_code):
            # 자기 전략 보유일 때만 평단으로 보정(unconfirmed→filled). 다른 전략 보유
            # 종목은 자기 진입가 유지.
            if is_own:
                self._tick_exit_rules.update_entry_price(
                    holding.stock_code,
                    float(holding.average_buy_price),
                )
            return False
        if not is_own:
            # 자기 전략이 진입하지 않은(다른 전략 소유) 종목 → 이 전략이 청산하지 않음.
            return False
        self._tick_exit_rules.register_entry(
            holding.stock_code,
            "momentum_breakout",
            float(holding.average_buy_price),
            datetime.now(KST),
        )
        return True

    def _finalize_exit_attempt(self, stock_code: str, succeeded: bool, reason: str) -> None:
        """exit 시도 후 상태 정리 — 성공 시에만 unregister/회로차단기 기록.

        실패 시(예: KIS rejected) 엔트리를 유지해 쿨다운 경과 후 다음 tick 에서 재시도.
        과거: 실패해도 unregister 돼서 고아 상태가 되고 이후 어떤 exit 도 발동 안 됨.
        """
        if not succeeded:
            return
        if self._tick_exit_rules:
            self._tick_exit_rules.unregister(stock_code)
        if self._tick_circuit_breaker:
            from app.worker.trading.strategy._shared.tick.circuit_breaker import classify_exit_reason

            kind = classify_exit_reason(reason)
            if kind == "loss":
                self._tick_circuit_breaker.record_loss(stock_code)
            elif kind == "profit":
                self._tick_circuit_breaker.record_profit(stock_code)
            # 매도 시각 기록 (post_sell_cooldown 용) — profit/loss/unknown 모두.
            self._tick_circuit_breaker.record_sell(stock_code)

    async def _dump_blacklist_snapshot(self) -> None:
        """블랙리스트 상태를 Redis에 기록 (API가 UI에 노출).

        이 메서드는 tick 루프에서 60초마다 호출되는 사실상 유일한 주기적 heartbeat다.
        거래일 롤오버 reset(_reset_intraday_state_if_needed)이 진입평가/청산 이벤트
        경로에서만 호출되던 탓에, 신규일에 후보가 전부 사전게이트에서 차단되면
        (진입평가 미도달) 전일 loss-streak·blocked 상태가 초기화되지 않은 채 fresh
        timestamp로 계속 publish됐다(2026-06-02 발견). 주기 heartbeat에서 롤오버를
        먼저 체크해 신규일 첫 tick에 전일 상태가 비워지도록 한다(가드 있어 기동 직후엔 보존).
        """
        self._reset_intraday_state_if_needed()
        if not self._redis:
            return
        import json
        from datetime import datetime as _dt

        cb = self._tick_circuit_breaker
        ev = self._tick_evaluator
        payload = {
            "updated_at": _dt.now(KST).isoformat(),
            "trading_mode": self._trading_mode,
            "loss_streak_blocked": cb.blacklist_snapshot() if cb else [],
            "loss_streak_warning": cb.loss_streak_snapshot() if cb else [],
            "evaluator_blocked": ev.blacklist_snapshot() if ev else [],
        }
        key = f"scalping:blacklist:{self._trading_mode}"
        await self._redis.set(key, json.dumps(payload, ensure_ascii=False), ex=300)

    async def _restore_daily_entry_counts(self) -> None:
        """당일 종목별 진입 횟수를 DB(오늘 체결된 매수 건수)에서 복원해 회로차단기에 시드한다.

        `TickCircuitBreaker._stock_daily_entries`는 인메모리라 엔진 재시작 시 0으로 리셋되어
        `max_daily_entries_per_stock` 캡이 무력화된다(같은 종목 재진입 난타의 원인). 시작 시
        오늘 매수 성공 건수로 시드해 재시작과 무관하게 일일 캡을 유지한다.
        상태는 record_entry가 카운트하는 BUY_SUCCESS_STATUSES와 동일하게 잡아야
        모의(simulated)·미확인(unconfirmed) 진입도 누락 없이 복원된다.
        """
        if not self._tick_circuit_breaker:
            return
        from sqlalchemy import func

        from app.domains.trade.models import Trade
        from app.worker.trading.core.defaults import BUY_SUCCESS_STATUSES

        today_start_utc = datetime.now(KST).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
        rows = (
            await self._db.execute(
                select(Trade.stock_code, func.count())
                .where(
                    Trade.strategy_type == self._strategy_type,
                    Trade.side == "buy",
                    Trade.status.in_(BUY_SUCCESS_STATUSES),
                    Trade.trading_mode == self._trading_mode,
                    Trade.created_at >= today_start_utc,
                )
                .group_by(Trade.stock_code)
            )
        ).all()
        counts = {code: int(n) for code, n in rows}
        self._tick_circuit_breaker.seed_daily_entries(counts)
        if counts:
            logger.info(
                "당일 진입 횟수 복원",
                strategy=self._strategy_type,
                stocks=len(counts),
                total=sum(counts.values()),
            )

    async def _restore_loss_streaks_and_last_entry(self) -> None:
        """엔진 재시작 시 종목별 연속손절 streak + 마지막 진입 시각 복원.

        `_stock_loss_streak`/`_stock_blocked_until`/`_last_entry_ts`도 인메모리라 재시작 시
        리셋된다(연속손절 cooldown·재진입 쿨다운 무력화). 오늘의 sell trade를 시간 역순으로
        훑어 첫 profit 만나기 전까지 연속 손실 수 = 현재 streak로 시드한다.
        """
        if not self._tick_circuit_breaker:
            return
        from sqlalchemy import select as _select

        from app.domains.trade.models import Trade
        from app.worker.trading.core.defaults import BUY_SUCCESS_STATUSES
        from app.worker.trading.strategy._shared.tick.circuit_breaker import classify_exit_reason

        today_start_utc = datetime.now(KST).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)

        # 1) 마지막 진입 시각 (재진입 쿨다운)
        buy_rows = (
            await self._db.execute(
                _select(Trade.stock_code, Trade.created_at)
                .where(
                    Trade.strategy_type == self._strategy_type,
                    Trade.side == "buy",
                    Trade.status.in_(BUY_SUCCESS_STATUSES),
                    Trade.trading_mode == self._trading_mode,
                    Trade.created_at >= today_start_utc,
                )
                .order_by(Trade.stock_code, Trade.created_at.desc())
            )
        ).all()
        last_entry: dict[str, datetime] = {}
        for code, ts in buy_rows:
            if code not in last_entry and ts is not None:
                last_entry[code] = ts.astimezone(KST)
        if last_entry:
            self._tick_circuit_breaker.seed_last_entry_ts(last_entry)

        # 2) 종목별 연속 손절 streak (sell 시각 역순 → 첫 profit까지 loss 카운트)
        #    + 일일 손실 누적(daily_losses, profit으로 리셋 안 됨)
        #    + 마지막 매도 시각(post_sell_cooldown 용)
        sell_rows = (
            await self._db.execute(
                _select(Trade.stock_code, Trade.trade_reason, Trade.created_at)
                .where(
                    Trade.strategy_type == self._strategy_type,
                    Trade.side == "sell",
                    Trade.status == "filled",
                    Trade.trading_mode == self._trading_mode,
                    Trade.created_at >= today_start_utc,
                )
                .order_by(Trade.stock_code, Trade.created_at.desc())
            )
        ).all()
        streak_by_stock: dict[str, tuple[int, datetime | None]] = {}
        daily_losses: dict[str, int] = {}
        last_sell: dict[str, datetime] = {}
        cur_code: str | None = None
        cur_streak = 0
        cur_last_loss_ts: datetime | None = None
        for code, reason, ts in sell_rows:
            if code != cur_code:
                # 종목 전환 — 직전 종목 streak 확정
                if cur_code is not None and cur_streak > 0 and cur_code not in streak_by_stock:
                    streak_by_stock[cur_code] = (cur_streak, cur_last_loss_ts)
                cur_code, cur_streak, cur_last_loss_ts = code, 0, None
            # 최초 sell(desc 정렬이라 가장 최근)이 마지막 매도 시각
            if code not in last_sell and ts is not None:
                last_sell[code] = ts.astimezone(KST)
            kind = classify_exit_reason(reason or "")
            if kind == "loss":
                daily_losses[code] = daily_losses.get(code, 0) + 1
                if cur_code == code and code not in streak_by_stock:
                    cur_streak += 1
                    if cur_last_loss_ts is None and ts is not None:
                        cur_last_loss_ts = ts.astimezone(KST)
            elif kind == "profit":
                # streak walk 종료(가장 최근 profit 이전 loss만 streak)
                if cur_code == code and cur_streak > 0 and code not in streak_by_stock:
                    streak_by_stock[code] = (cur_streak, cur_last_loss_ts)
                if cur_code == code:
                    streak_by_stock.setdefault(code, (0, None))
        # 마지막 종목 마무리
        if cur_code is not None and cur_code not in streak_by_stock and cur_streak > 0:
            streak_by_stock[cur_code] = (cur_streak, cur_last_loss_ts)
        # streak 0인 마커는 제거
        streak_by_stock = {c: v for c, v in streak_by_stock.items() if v[0] > 0}
        if streak_by_stock:
            self._tick_circuit_breaker.seed_loss_streaks(streak_by_stock)
        if daily_losses:
            self._tick_circuit_breaker.seed_daily_losses(daily_losses)
        if last_sell:
            self._tick_circuit_breaker.seed_last_sell_ts(last_sell)
        if last_entry or streak_by_stock or daily_losses or last_sell:
            logger.info(
                "연속손절·재진입·일일손실·매도시각 상태 복원",
                strategy=self._strategy_type,
                last_entry_stocks=len(last_entry),
                streak_stocks=len(streak_by_stock),
                daily_loss_stocks=len(daily_losses),
                last_sell_stocks=len(last_sell),
            )

    def _reset_intraday_state_if_needed(self) -> None:
        today = datetime.now(KST).strftime("%Y-%m-%d")
        if today == self._state_date:
            return
        # 최초 호출(_state_date="")은 새 거래일 롤오버가 아니라 기동 직후 초기화다.
        # 여기서 reset_daily 를 돌리면 start() 의 _restore_daily_entry_counts 가 DB 에서
        # 복원한 당일 진입 카운트(max_daily_entries_per_stock 캡)·loss streak 등이 즉시
        # 초기화돼, 재시작 후 같은 종목 재진입이 1회씩 뚫린다(2026-06-01 034220·005930·090710).
        # 날짜만 스탬프하고 reset 은 생략 — 진짜 롤오버(전일→당일)에서만 초기화한다.
        if not self._state_date:
            self._state_date = today
            return
        self._state_date = today
        self._reentry_block_until.clear()
        self._entry_blocked_stocks.clear()
        self._gap_down_blocked_stocks.clear()
        if self._tick_exit_rules:
            self._tick_exit_rules.reset_daily()
        if self._tick_circuit_breaker:
            self._tick_circuit_breaker.reset_daily()
        if self._tick_evaluator:
            self._tick_evaluator.reset_intraday_vwap()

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
        """주문 실패 차단 + 손실 후 재진입 대기 검사.

        max_daily_entries_per_stock 검사는 TickCircuitBreaker.can_enter 로 이전됨.
        현재 함수는 production 흐름에서 호출되지 않지만 단위 테스트 인터페이스로 유지.
        (entry_blocked_stocks / reentry_block_until 룰의 production 활성화는 별도 작업)
        """
        self._reset_intraday_state_if_needed()
        blocked_reason = self._entry_blocked_stocks.get(stock_code)
        if blocked_reason:
            return False, f"주문 실패 차단 종목 ({blocked_reason})"
        blocked_until = self._reentry_block_until.get(stock_code)
        if blocked_until and datetime.now(KST) < blocked_until.astimezone(KST):
            remaining = int((blocked_until.astimezone(KST) - datetime.now(KST)).total_seconds() // 60) + 1
            return False, f"손실 후 재진입 대기 중 ({remaining}분)"
        return True, "OK"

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
            h, lo, pc = highs[i], lows[i], closes[i - 1]
            tr = max(h - lo, abs(h - pc), abs(lo - pc))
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
                    .where(ScanLog.strategy_type == self._strategy_type, ScanLog.trading_mode == self._trading_mode)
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

            from app.worker.trading.strategy._shared.candle import Candle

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
            # 당일 시가 (daily[0] = 당일 캔들)
            today_open = float(daily[0].open_price) if daily[0].open_price > 0 else 0.0
            # 전일 거래량 (Gap 3: 장전 재료 급등 배제용)
            prev_vol = int(daily[1].volume) if daily[1].volume > 0 else 0

            if prev_close > 0:
                self._tick_evaluator.update_prev_close(stock_code, prev_close)
            if avg_vol > 0:
                self._tick_evaluator.update_day_avg_volume(stock_code, avg_vol)
            if today_open > 0:
                self._tick_evaluator.update_day_open(stock_code, today_open)
                self._daily_open_cache[stock_code] = today_open
            if prev_vol > 0:
                self._tick_evaluator.update_prev_day_volume(stock_code, prev_vol)
            logger.debug(
                "tick evaluator seed",
                stock_code=stock_code,
                prev_close=prev_close,
                avg_vol=avg_vol,
                day_open=today_open,
                prev_vol=prev_vol,
                strategy=self._strategy_type,
            )
        except Exception as e:
            logger.debug("tick evaluator seed 실패", stock_code=stock_code, error=str(e))

    async def _poll_asking_prices(self) -> None:
        """[Phase 1 Shadow] 추적 종목 호가를 REST로 5초 간격 폴링 → evaluator 주입.

        웹소켓 H0STASP0 구독은 MAX_WS_SUBSCRIPTIONS(40) 쿼터를 소모하므로,
        Phase 1 에서는 REST `get_asking_price` 폴링으로 대체한다.
        한 사이클에 추적 종목 최대 5개를 순차 조회 → 5종목 / 5초 = 평균 1 req/s.
        KIS 한도(실전 20 req/s, 모의 4 req/s) 대비 여유 충분.
        """

        poll_interval = 5.0  # mock 4req/s 공유 환경 → 5초 간격 (다른 전략과 경쟁 완화)
        while self._is_running:
            try:
                # 장외 시간에는 폴링 중지 — API 낭비 방지
                from app.common.market.timezone import now_kst as _now_kst

                _now = _now_kst()
                _now_min = _now.hour * 60 + _now.minute
                if (
                    not is_kr_business_day(_now)
                    or _now_min < MARKET_OPEN_HOUR * 60
                    or _now_min >= SCALPING_FORCE_EXIT_HOUR * 60 + SCALPING_FORCE_EXIT_MIN
                ):
                    await asyncio.sleep(60)
                    continue

                # 점심 진입 일시정지 구간 — 신규 진입을 안 하므로 호가 폴링도 중지 (API 절약).
                # 보유 포지션 청산은 tick(체결가) 기반이라 호가 폴링과 무관.
                if self._tick_evaluator and self._tick_evaluator.is_in_lunch_pause(_now):
                    await asyncio.sleep(60)
                    continue

                # 오전 진입창 마감(max_entry_hhmm) 이후 — 신규 진입 없으므로 호가 폴링 중지.
                # scalping_vwap 은 11:00 컷오프라 11:00~15:05 동안 5종목/5초 폴링이 낭비됐다.
                # max_entry_hhmm=0(종일 진입 전략)이면 is_after_max_entry 가 항상 False 라 영향 없음.
                if self._tick_evaluator and self._tick_evaluator.is_after_max_entry(_now):
                    await asyncio.sleep(60)
                    continue

                codes = list(self._candles.keys())[:5]
                for code in codes:
                    if not self._is_running:
                        break
                    # 블랙리스트 종목은 해제 시각 전까지 호가 REST 요청 자체를 건너뛴다.
                    if self._tick_evaluator and self._tick_evaluator.is_blacklisted(code, _now):
                        continue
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
                            if self._tick_evaluator:
                                self._tick_evaluator.update_day_open(stock_code, today_open)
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

    async def _get_latest_scan_log(self):
        from app.domains.scan_log.models import ScanLog

        return (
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

    async def start(self) -> None:
        """엔진 시작"""
        self._is_running = True
        logger.info("엔진 시작", strategy_type=self._strategy_type, label="스캘핑")

        await self._init_kis()
        await self._load_config()
        # KIS↔DB 체결 정합성 검증은 오케스트레이터(multi_engine)에서 사이클당 1회.

        # 기존 구독 종목의 과거 분봉 사전 로드 (재기동 시 즉시 지표 계산 가능)
        await self._preload_candles()

        # 장중 재시작 시 당일 시가 복원 (시가 하회 필터 정상화)
        await self._restore_daily_open_price()

        # 전일 이전 매수 잔여분(intraday carry-over) 강제 청산
        await self._force_close_carryover_holdings()

        # 회로차단기 자본 기준 설정 (PnL% 계산용)
        if self._tick_circuit_breaker and self._capital_manager:
            cap = self._capital_manager.get_remaining_capital(self._strategy_type)
            self._tick_circuit_breaker.set_capital_base(float(cap))

        # 장중 재시작 시 당일 종목별 진입 횟수 복원 (인메모리 캡이 재시작으로 리셋되는 문제 보정)
        try:
            await self._restore_daily_entry_counts()
        except Exception as e:
            logger.warning(
                "당일 진입 횟수 복원 실패 (엔진은 계속 실행)",
                error=str(e),
                strategy=self._strategy_type,
            )

        # 장중 재시작 시 연속손절 streak·마지막 진입 시각 복원 (cooldown 무력화 보정)
        try:
            await self._restore_loss_streaks_and_last_entry()
        except Exception as e:
            logger.warning(
                "연속손절·재진입 상태 복원 실패 (엔진은 계속 실행)",
                error=str(e),
                strategy=self._strategy_type,
            )

        # 엔진 재시작 시 기존 보유 종목을 TickExitRules에 등록 (미등록 시 exit 작동 안 함)
        try:
            existing_holdings = await self._portfolio.get_holdings()
            for h in existing_holdings:
                if h.strategy_type == self._strategy_type and self._ensure_exit_registered(h):
                    logger.info(
                        "기존 보유 종목 exit 등록",
                        stock_code=h.stock_code,
                        buy_price=h.average_buy_price,
                        strategy=self._strategy_type,
                    )
        except Exception as e:
            logger.warning("기존 보유 종목 exit 등록 실패", error=str(e))

        # tick evaluator 전일 종가/일평균 거래량 seed (기존 candidate)
        if self._tick_evaluator and self._candles:
            for code in list(self._candles.keys()):
                await self._seed_tick_evaluator(code)

        try:
            await self._redis.xgroup_create(STREAM_KEY, self._consumer_group, id="0", mkstream=True)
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
                # scalping_vwap 은 11:07 이후 잔여 청산 후 다음 장까지 sleep.
                _market_close = SCALPING_FORCE_EXIT_HOUR * 60 + SCALPING_FORCE_EXIT_MIN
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
                    self._consumer_group,
                    self._consumer_name,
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
                            await self._redis.xack(STREAM_KEY, self._consumer_group, mid)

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

        틱이 안 들어오는 종목도 TickExitRules 타임아웃/손절이 작동하도록 REST 폴링.
        """
        if not self._tick_exit_rules:
            return

        holdings = await self._portfolio.get_holdings()
        if not holdings:
            return

        for h in holdings:
            if h.strategy_type != self._strategy_type:
                continue
            if self._is_sell_pending(h.stock_code):
                continue
            try:
                # 고아 holding 방어: 반복된 exit 실패로 엔트리가 사라졌거나
                # 엔진 재시작 직후 등 어떤 이유로든 tick_exit_rules에 엔트리가 없으면
                # momentum_breakout 으로 재등록해 exit 복구. fallback 파라미터는 config
                # 주입 시 모듈 _DEFAULT_PARAMS(-0.6%/180s)가 아니라 config 의 가장 보수적
                # 값(scalping_vwap: -2%/300s) — register_entry → self._default_params.
                if self._ensure_exit_registered(h):
                    logger.info(
                        "고아 holding exit 재등록",
                        stock_code=h.stock_code,
                        strategy=self._strategy_type,
                    )

                from app.common.stock.code import kis_query_code

                current_price = 0
                for qc in kis_query_code(h.stock_code):
                    price_data = await self._kis_stock.get_price(qc)
                    if price_data.current_price > 0:
                        current_price = price_data.current_price
                        break
                if current_price <= 0:
                    continue

                tick_exit = self._tick_exit_rules.check_exit(h.stock_code, float(current_price))
                if tick_exit is not None:
                    from app.worker.trading.strategy._shared.tick.tick_exit_rules import TickExitSignal as ExitSignal

                    exit_signal = ExitSignal(
                        stock_code=h.stock_code,
                        reason=tick_exit.reason,
                        sell_ratio=tick_exit.sell_ratio,
                        current_price=tick_exit.current_price,
                        target_price=tick_exit.target_price,
                    )
                    logger.info(
                        "보유종목 청산 (주기 체크)",
                        stock_code=h.stock_code,
                        reason=tick_exit.reason,
                        price=current_price,
                        strategy=self._strategy_type,
                    )
                    succeeded = await self._execute_exit(h, current_price, exit_signal)
                    self._finalize_exit_attempt(h.stock_code, bool(succeeded), tick_exit.reason)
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
        """scalping_vwap 강제 청산 시각(11:07) 이후 또는 장 외에 보유 종목이 있으면 전량 시장가 청산.

        장중-매매창(09:00~11:07)에 호출되면 no-op. 그 외(11:07 이후·장외)에서는
        어제 매수 후 청산 못 한 잔여분까지 포함해 정리를 시도한다. 장 시작 전에는
        `_execute_sell` 이 '장종료' 거절을 받으면 `_schedule_exit_retry` 로 다음 장
        시작까지 대기.
        """
        now_kst = datetime.now(KST)
        open_time = MARKET_OPEN_HOUR * 60 + MARKET_OPEN_MIN
        close_time = SCALPING_FORCE_EXIT_HOUR * 60 + SCALPING_FORCE_EXIT_MIN
        current_time = now_kst.hour * 60 + now_kst.minute

        # 매매창(09:00 ~ 11:07) 에는 개별 exit 규칙이 처리 — force close 건너뜀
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
                if trade.status in SELL_SUCCESS_STATUSES:
                    self._clear_exit_retry(h.stock_code)
                    self._mark_sell_pending(h.stock_code)
                    if self._capital_manager:
                        await self._capital_manager.release(self._strategy_type, trade.price * trade.quantity)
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

        # 틱 기반 평가 + 진입/청산
        if self._tick_evaluator:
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
                    # 고아 holding 방어: 엔트리가 없는데 보유 중이면 momentum_breakout으로 재등록
                    holding_for_reregister = await self._portfolio.get_holding(stock_code)
                    if holding_for_reregister and self._ensure_exit_registered(holding_for_reregister):
                        logger.info(
                            "고아 holding exit 재등록",
                            stock_code=stock_code,
                            strategy=self._strategy_type,
                        )

                    tick_exit = self._tick_exit_rules.check_exit(stock_code, float(current_price))
                    if tick_exit is not None:
                        holding = holding_for_reregister or await self._portfolio.get_holding(stock_code)
                        if holding and not self._is_sell_pending(stock_code):
                            from app.worker.trading.strategy._shared.tick.tick_exit_rules import (
                                TickExitSignal as ExitSignal,
                            )

                            exit_signal = ExitSignal(
                                stock_code=stock_code,
                                reason=tick_exit.reason,
                                sell_ratio=tick_exit.sell_ratio,
                                current_price=tick_exit.current_price,
                                target_price=tick_exit.target_price,
                            )
                            succeeded = await self._execute_exit(holding, float(current_price), exit_signal)
                            self._finalize_exit_attempt(stock_code, bool(succeeded), tick_exit.reason)

                # 신호 평가 → 파이프라인 기록 → 매수
                event, reason, details = self._tick_evaluator.evaluate_with_reason(stock_code)

                # 파이프라인 추적: 같은 종목+같은 사유 카테고리 반복 기록 방지
                # cache key는 reason의 괄호 앞(카테고리)만 사용. strength_low(99...)처럼
                # 가변 값이 매번 달라져 cooldown이 무력화되는 것을 방지.
                if reason and reason != "cooldown" and reason != "no_ticks":
                    reason_category = reason.split("(", 1)[0]
                    reject_key = f"{stock_code}:{reason_category}"
                    prev = self._tick_reject_cache.get(reject_key)
                    now_sec = int(time.monotonic())
                    if prev is None or now_sec - prev >= 30:
                        self._tick_reject_cache[reject_key] = now_sec
                        try:
                            scan_log = await self._get_latest_scan_log()
                            if scan_log:
                                from uuid import uuid4

                                from app.common.logging.scan_detail_logger import record_scan_detail
                                from app.worker.trading.strategy._shared.tick.tick_evaluator import is_near_miss

                                # pipeline_id: 종목별 Redis 캐시 (30분 TTL)
                                pipe_key = f"pipeline:scalping:{stock_code}"
                                pipe_id = await self._redis.get(pipe_key)
                                if not pipe_id:
                                    pipe_id = str(uuid4())
                                    await self._redis.set(pipe_key, pipe_id, ex=1800)

                                if event is not None:
                                    await record_scan_detail(
                                        self._db,
                                        scan_log_id=scan_log.id,
                                        stock_code=stock_code,
                                        stock_name="",
                                        phase="signal",
                                        signals=event.signals,
                                        score=event.score * 100,
                                        detail=f"tick:{','.join(event.signals)}",
                                        price_at_event=current_price,
                                        strategy_type=self._strategy_type,
                                        trading_mode=self._trading_mode,
                                        pipeline_id=pipe_id,
                                        # 호가/구간 틱 피처 영속화 — 사후 임계값 튜닝 카운터팩추얼용.
                                        # imbalance_ratio·range_position·range_width_pct 등이 forward price와
                                        # 결합되어 "임계값 X였다면 이 신호가 빠졌고 그게 이득이었나" 분석 가능.
                                        context=dict(event.details) if event.details else None,
                                    )
                                else:
                                    if is_near_miss(details):
                                        await record_scan_detail(
                                            self._db,
                                            scan_log_id=scan_log.id,
                                            stock_code=stock_code,
                                            stock_name="",
                                            phase="signal_shadow",
                                            block_reason=reason,
                                            price_at_event=current_price,
                                            strategy_type=self._strategy_type,
                                            trading_mode=self._trading_mode,
                                            pipeline_id=pipe_id,
                                            context=dict(details),
                                        )
                                    else:
                                        await record_scan_detail(
                                            self._db,
                                            scan_log_id=scan_log.id,
                                            stock_code=stock_code,
                                            stock_name="",
                                            phase="entry_rejected",
                                            block_reason=reason,
                                            price_at_event=current_price,
                                            strategy_type=self._strategy_type,
                                            trading_mode=self._trading_mode,
                                            pipeline_id=pipe_id,
                                        )
                                await self._safe_commit()
                        except Exception:
                            await self._safe_rollback()

                if event is not None:
                    self._tick_signal_count += 1
                    logger.info(
                        "tick_signal",
                        stock_code=event.stock_code,
                        signals=event.signals,
                        score=event.score,
                        price=event.price,
                        **event.details,
                    )
                    await self._tick_entry_executor.try_enter(
                        event,
                        portfolio=self._portfolio,
                        order_gateway=self._order_gateway,
                        capital_manager=self._capital_manager,
                        strategy_type=self._strategy_type,
                        db=self._db,
                        kis_stock=self._kis_stock,
                        max_holdings=self._risk_manager._max_concurrent_holdings if self._risk_manager else 6,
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
                tick_signals=self._tick_signal_count,
                tick_daily_entries=self._tick_circuit_breaker.daily_entries if self._tick_circuit_breaker else None,
                tick_daily_losses=self._tick_circuit_breaker.daily_losses if self._tick_circuit_breaker else None,
                tick_daily_pnl_pct=f"{self._tick_circuit_breaker.daily_pnl_pct:.2%}"
                if self._tick_circuit_breaker
                else None,
                strategy=self._strategy_type,
            )
            self._last_status_log = now_mono
            # Redis에 블랙리스트 스냅샷 dump (API/UI 조회용)
            try:
                await self._dump_blacklist_snapshot()
            except Exception as e:
                logger.debug("블랙리스트 스냅샷 dump 실패", error=str(e))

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
                    from app.worker.trading.strategy._shared.candle import Candle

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
        # 5분봉 추세 게이트용 — evaluator에 1분봉 리스트 전달 (최신 먼저)
        if self._tick_evaluator:
            self._tick_evaluator.update_minute_candles(stock_code, agg.get_candles())

        # 0. scalping_vwap 강제 청산 (KST 11:07 = max_entry + max_hold + 슬랙 이후 보유 종목 매도)
        holding = await self._portfolio.get_holding(stock_code)
        now_kst = datetime.now(KST)
        market_close_time = SCALPING_FORCE_EXIT_HOUR * 60 + SCALPING_FORCE_EXIT_MIN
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
            if trade.status in SELL_SUCCESS_STATUSES:
                self._clear_exit_retry(stock_code)
                self._mark_sell_pending(stock_code)
                if self._capital_manager:
                    await self._capital_manager.release(self._strategy_type, trade.price * trade.quantity)
            elif trade.status == "rejected":
                self._schedule_exit_retry(stock_code, trade.error_message or "market_close_rejected")
            return

        # 이미 보유 중인 종목은 신규 진입 평가 스킵 (exit은 틱 평가 블록에서 처리)
        # 미보유 종목도 여기서 종료 — 진입은 위의 틱 평가 블록이 담당
        return
