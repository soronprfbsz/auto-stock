"""스윙 매매 엔진 — 공시 기반 / RSI 모멘텀 전략 공용"""

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any

import redis.asyncio as aioredis
import structlog
from sqlalchemy import and_, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.logging.scan_detail_logger import record_entry_detail
from app.common.market.calendar import is_kr_business_day, is_kr_holiday
from app.common.market.timezone import KST
from app.common.notification.telegram import send_telegram
from app.config import settings
from app.domains.disclosure.models import Disclosure
from app.domains.setting.repositories import SettingRepository
from app.domains.trade.models import Trade
from app.external.kis.domestic_stock import KisDomesticStock
from app.worker.trading.ai_advisor.config import create_ai_advisor
from app.worker.trading.core.defaults import BUY_SUCCESS_STATUSES, SELL_SUCCESS_STATUSES
from app.worker.trading.core.engine_base import EngineBase
from app.worker.trading.executor.risk_manager import RiskManager, calculate_net_profit
from app.worker.trading.exit import resolve_exit_config
from app.worker.trading.strategy.swing.analyzer import SwingAnalyzer
from app.worker.trading.strategy.swing.collector import SwingDisclosureCollector
from app.worker.trading.strategy.swing.partial_exit import (
    compute_partial_sell,
    partial_levels_done_from_sold,
)

logger = structlog.get_logger()

# 매수 윈도우: 09:45 ~ 10:30 (분 단위). 갭 흡수 후 표준 진입 시점부터 45분간
# 매분 재시도. 윈도우 통째로 놓치는 경우는 start() 의 catchup 이 처리한다.
_SWING_ENTRY_START_MIN = 9 * 60 + 45  # 585
_SWING_ENTRY_END_MIN = 10 * 60 + 30  # 630
# 늦은 컨테이너 시작 시 catchup 가능 한도. 14:00 이후는 청산 체크 시간대라 catchup
# 은 하지 않고 다음 날로 이월한다 (entered_at NULL 후보는 N일 윈도우 안에서만 살아 있음).
_SWING_CATCHUP_END_MIN = 14 * 60  # 840
# entered_at NULL 후보의 최대 보존 기간. 한 번 미진입한 후보가 영구 누적돼 의도와
# 다른 시점에 매수되는 것을 방지. 4일 = 주말 + 하루 공휴일 흡수 (월요일 catchup 케이스
# 까지 살리되 그 이후는 진입 의미 소실로 간주).
_SWING_MAX_CANDIDATE_AGE_DAYS = 4

_DEFAULTS = {
    "max_hold_days": 10,
    "stop_loss_pct": -0.04,
    "take_profit_pct": 0.12,
    "partial_take_profit_pct": 0.06,
    "partial_take_profit_ratio": 0.5,
    "no_reaction_days": 3,
    "max_holdings": 5,
    "min_ai_score": 20,  # final_score(total+quant_bonus) 기준
    "gap_limit_pct": 0.08,
}

# 이벤트 타입별 갭 상한 — 수주/실적은 갭이 자연스럽고, 자사주는 갭 없이 조용히 오름
_GAP_LIMITS_BY_EVENT: dict[str, float] = {
    "earnings": 0.10,
    "contract": 0.10,
    "buyback": 0.05,
    "approval": 0.10,
    "other": 0.08,
}


def _trade_time(trade: object) -> "datetime":
    """체결 시각 반환 (executed_at 우선, 없으면 created_at 폴백)"""
    return getattr(trade, "executed_at", None) or getattr(trade, "created_at")


def _add_business_days(start: datetime, days: int) -> datetime:
    """영업일 기준으로 N일 뒤 날짜 계산"""
    current = start
    added = 0
    while added < days:
        current += timedelta(days=1)
        if current.weekday() >= 5:
            continue
        if is_kr_holiday(current.date()):
            continue
        added += 1
    return current


def _business_days_between(start: datetime, end: datetime) -> int:
    days = 0
    current = start.date()
    end_date = end.date()
    while current < end_date:
        current += timedelta(days=1)
        if current.weekday() >= 5:
            continue
        if is_kr_holiday(current):
            continue
        days += 1
    return days


class SwingEngine(EngineBase):
    """스윙 매매 엔진 (공시 기반 / RSI 모멘텀)"""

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
            default_strategy_type="swing",
        )

        self._collector = SwingDisclosureCollector(db)
        self._analyzer = SwingAnalyzer()

        # 시장 레짐 캐시 — RSI 모멘텀 스캔에서만 갱신되지만, MA20 눌림목이 동일
        # 진입 경로(_rsi_momentum_entry)를 공유하므로 전략 종류와 무관하게 초기화한다.
        # (RSI 분기 안에서만 초기화하면 MA20 진입 시 AttributeError → 매수 무산)
        self._rsi_market_regime: str = "normal"  # 당일 캐시
        self._rsi_regime_date: str = ""

        if self._strategy_type == "swing_rsi_momentum":
            from app.worker.trading.strategy.swing.rsi_momentum_scorer import RsiMomentumScorer

            rsi_cfg = (strategy_config or {}).get("rsi_momentum", {})
            self._rsi_scorer = RsiMomentumScorer(
                min_rsi_threshold=rsi_cfg.get("rsi_threshold", 30.0),
                min_3m_performance=rsi_cfg.get("min_3m_performance", 0.0),
            )
            self._is_rsi_momentum = True
        else:
            self._is_rsi_momentum = False

        # swing_ma20_pullback: MA20 ±2% + 양봉 반등 + 거래량 1.3× 신호 (백테스트 2026-05-26).
        # RsiMomentumScanService와 동일한 일봉 스캔 + 진입 흐름을 재사용하므로 별도 scorer는
        # ScanService 내부에 둔다. 시장 레짐 캐시는 RSI 전용 — MA20은 normal로 남아 multiplier=1.0.
        self._is_ma20_pullback = self._strategy_type == "swing_ma20_pullback"

        self._risk_manager: RiskManager | None = None
        self._analysis_done_today: str = ""
        self._entry_attempted_today: str = ""
        self._entry_expired_today: str = ""
        self._non_business_day_logged: str = ""
        # 완료한 분할익절 레벨 수 {종목: n}. 다단계 분할(예: +1/+2/+3% 각 25%)용.
        self._partial_levels_done: dict[str, int] = {}
        self._exit_checked_hour: str = ""  # 매시 정각 청산 체크 dedup 마커 "YYYY-MM-DD:HH"
        self._cfg: dict[str, Any] = dict(_DEFAULTS)
        # 분할익절 레벨 [(임계pnl, 원수량대비비율)]. _load_config에서 exit_rules로 덮어씀.
        self._cfg["partial_levels"] = [(_DEFAULTS["partial_take_profit_pct"], _DEFAULTS["partial_take_profit_ratio"])]
        self._rsi_exit_threshold: float = 70
        self._bollinger_upper_exit: bool = True

        # position_sizing 기본값 (_load_config에서 덮어씀)
        self._parse_common_position_sizing(None)

    async def _load_config(self) -> None:
        repo = SettingRepository(self._db)

        if self._injected_config:
            config = self._injected_config
        else:
            strategy_cfg = await repo.find_active_strategy_config("strategy")
            config = strategy_cfg.config if strategy_cfg else None

        if config:
            for key in _DEFAULTS:
                val = config.get(key)
                if val is not None:
                    self._cfg[key] = val
            # exit_rules 구조 파싱 → self._cfg 에 반영
            ec = resolve_exit_config(config, strategy_type=self._strategy_type)
            self._cfg["stop_loss_pct"] = ec.stop_loss.pct
            self._cfg["take_profit_pct"] = ec.take_profit.pct
            # 다단계 분할익절: 모든 레벨을 (임계pnl, 원수량대비비율)로 저장.
            # swing_ma20_pullback=[+1/+2/+3% 각 0.25], 형제 swing=[+6% 0.5] 단일.
            levels = ec.partial_take_profit.levels
            if levels:
                self._cfg["partial_levels"] = [(lv.pct, lv.sell_ratio) for lv in levels]
            if ec.max_hold.is_enabled and ec.max_hold.mode == "days":
                self._cfg["max_hold_days"] = ec.max_hold.value
            if ec.no_reaction.is_enabled:
                self._cfg["no_reaction_days"] = ec.no_reaction.days
            # custom 섹션 (rsi_momentum 청산 파라미터 등)
            custom_cfg = config.get("custom", {})
            self._rsi_exit_threshold = custom_cfg.get("rsi_exit_threshold", 70)
            self._bollinger_upper_exit = custom_cfg.get("bollinger_upper_exit", True)
            # 커스텀 AI 프롬프트가 있으면 적용
            custom_prompt = config.get("ai_prompt")
            if custom_prompt:
                ai = create_ai_advisor(strategy_type="swing", custom_prompt=custom_prompt)
                self._analyzer = SwingAnalyzer(ai=ai)
            logger.info("스윙 설정 로드", strategy=self._strategy_type, config=self._cfg)

        # 리스크 설정: config 내부 risk 필드 우선, 없으면 별도 risk config 폴백
        risk_config = {}
        if config and config.get("risk"):
            risk_config = config["risk"]
        else:
            risk_cfg = await repo.find_active_strategy_config("risk")
            risk_config = risk_cfg.config if risk_cfg else {}
        self._risk_manager = RiskManager(risk_config)

        # position_sizing 설정 로드 (없으면 기본값 유지)
        ps = (config or {}).get("position_sizing", {})
        if ps:
            self._ps_min_ratio = ps.get("min_ratio", self._ps_min_ratio)
            self._ps_base_ratio = ps.get("base_ratio", self._ps_base_ratio)
            self._ps_max_ratio = ps.get("max_ratio", self._ps_max_ratio)
            self._ps_tier_max_threshold = ps.get("tier_max_threshold", self._ps_tier_max_threshold)
            self._ps_tier_base_threshold = ps.get("tier_base_threshold", self._ps_tier_base_threshold)

    async def _init_kis(self) -> None:
        await super()._init_kis()
        # swing 고유: collector 에도 거래 모드 전파
        if self._collector is not None:
            self._collector._trading_mode = self._trading_mode

    async def _restore_partial_done(self) -> None:
        """재시작 시 분할 익절 완료 상태 복구 (현재 포지션 매수 시점 기준)"""
        holdings = await self._portfolio.get_holdings()
        for h in holdings:
            # 현재 포지션의 가장 최근 매수 시점 확인 (체결시각 기준, NULL이면 생성시각 폴백)
            _buy_time_col = func.coalesce(Trade.executed_at, Trade.created_at)
            latest_buy = (
                await self._db.execute(
                    select(Trade)
                    .where(
                        Trade.stock_code == h.stock_code,
                        Trade.side == "buy",
                        Trade.status.in_(["filled", "simulated", "unconfirmed"]),
                        Trade.trading_mode == self._trading_mode,
                    )
                    .order_by(_buy_time_col.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()

            if not latest_buy:
                continue  # 매수 이력 없으면 신규 판단 불가 → 안전하게 미완료로 둠

            buy_time = _trade_time(latest_buy)

            # 현재 포지션 매수 이후 매도 수량 합계 (체결시각 기준)
            _sell_time_col = func.coalesce(Trade.executed_at, Trade.created_at)
            total_sold: int = (
                await self._db.execute(
                    select(func.sum(Trade.quantity)).where(
                        Trade.stock_code == h.stock_code,
                        Trade.side == "sell",
                        Trade.status.in_(["filled", "simulated", "unconfirmed"]),
                        Trade.trading_mode == self._trading_mode,
                        _sell_time_col > buy_time,
                    )
                )
            ).scalar() or 0

            # 0 < 매도합계 < 매수수량 → 부분 청산 완료. 매도비율로 완료 레벨 수 역산.
            if 0 < total_sold < latest_buy.quantity:
                done = partial_levels_done_from_sold(total_sold, latest_buy.quantity, self._cfg["partial_levels"])
                if done > 0:
                    self._partial_levels_done[h.stock_code] = done
                    logger.info(
                        "분할익절 상태 복구",
                        strategy=self._strategy_type,
                        stock_code=h.stock_code,
                        buy_qty=latest_buy.quantity,
                        sold_qty=total_sold,
                        levels_done=done,
                        buy_at=buy_time,
                    )

    async def start(self) -> None:
        self._is_running = True
        await self._init_kis()
        await self._load_config()
        # KIS↔DB 체결 정합성 검증은 오케스트레이터(multi_engine)에서 사이클당 1회.
        await self._restore_partial_done()
        if self._is_rsi_momentum:
            strategy_label = "스윙(RSI)"
        elif self._is_ma20_pullback:
            strategy_label = "스윙(MA20)"
        else:
            strategy_label = "스윙(공시)"
        logger.info("엔진 시작", strategy_type=self._strategy_type, label=strategy_label)

        # 매수 윈도우 catchup — 늦은 시작/재기동으로 09:45~10:30 윈도우를 놓친
        # 케이스에서 12:00 이전이면 1회 매수 시도. 정상 시작(<09:45) 이거나
        # 12:00 이후 시작은 catchup 안 함 (다음 날 윈도우로 이월).
        try:
            await self._catchup_entry_on_start()
        except Exception as e:
            logger.error("스윙 catchup 매수 실패 (엔진은 계속 실행)", strategy=self._strategy_type, error=str(e))

        _status_counter = 0
        while self._is_running:
            try:
                now = datetime.now(KST)
                today = now.strftime("%Y-%m-%d")
                hour, minute = now.hour, now.minute

                if not is_kr_business_day(now):
                    if self._non_business_day_logged != today:
                        logger.info("비영업일로 스윙 엔진 대기", strategy_type=self._strategy_type, date=today)
                        self._non_business_day_logged = today
                    await asyncio.sleep(300)
                    continue

                # 상태 로그 (10분마다)
                _status_counter += 1
                if _status_counter % 10 == 1:
                    holdings_count = await self._portfolio.get_holdings_count()
                    logger.info(
                        "엔진 상태",
                        strategy_type=self._strategy_type,
                        time=f"{hour:02d}:{minute:02d}",
                        holdings=holdings_count,
                        analysis_done=self._analysis_done_today == today,
                        entry_done=self._entry_attempted_today == today,
                    )

                # 분석 시간:
                #   - RSI 모멘텀 / MA20 눌림목: 15:40~15:50 (장 마감 후 일봉 분석)
                #   - 공시: 16:00~16:05 (장 마감 후 DART 공시 수집)
                if self._is_rsi_momentum or self._is_ma20_pullback:
                    analysis_hour, analysis_min_start, analysis_min_end = 15, 40, 50
                else:
                    analysis_hour, analysis_min_start, analysis_min_end = 16, 0, 5

                if (
                    hour == analysis_hour
                    and analysis_min_start <= minute < analysis_min_end
                    and self._analysis_done_today != today
                ):
                    await self._daily_analysis()
                    self._analysis_done_today = today
                    continue

                # 진입 시각: 두 전략 모두 익일 09:45 단일 매수.
                # 갭상승 흡수 후 학술/실무 표준 진입 시간. 09:45~10:30 윈도우 안에서
                # 매분 재시도. 매수 루프는 disclosure.entered_at 마킹 + already_holding 가드로
                # idempotent하므로, 일시적 KIS 오류로 누락된 후보만 다음 분에 재시도된다.
                # `continue` 를 쓰면 while 끝의 sleep(60)을 건너뛰어 폭주가 발생 — 사용 금지.
                # 윈도우를 통째로 놓친 케이스(서버 재기동 등)는 start() 의 catchup 이 처리.
                now_min = hour * 60 + minute
                if self._is_rsi_momentum:
                    if _SWING_ENTRY_START_MIN <= now_min < _SWING_ENTRY_END_MIN:
                        await self._rsi_momentum_entry()
                        self._entry_attempted_today = today
                    # 14:00~14:10 청산 체크
                    elif hour == 14 and minute < 10:
                        await self._rsi_momentum_check_exits()
                        await asyncio.sleep(300)
                        continue
                elif self._is_ma20_pullback:
                    if _SWING_ENTRY_START_MIN <= now_min < _SWING_ENTRY_END_MIN:
                        await self._ma20_pullback_entry()
                        self._entry_attempted_today = today
                    # 매시 정각 청산 체크(09:00~15:00 KST, 시간당 1회). 2026-06-12: 14:00
                    # 단일 평가 → 매시 정각. 장중 분할익절(원수량 25%×3)·손절을 더 자주
                    # 평가해 작은 이득이 손실로 반전하는 노출을 줄인다(_check_exits가
                    # 현재가 기준 TP/SL/분할/무반응/만기 평가).
                    if 9 <= hour <= 15 and self._exit_checked_hour != f"{today}:{hour}":
                        await self._check_exits()
                        self._exit_checked_hour = f"{today}:{hour}"
                    # 장중(09:00~15:30)엔 60초 폴링으로 다음 정각을 보장하고, 공통 sleep
                    # 블록(10:00→14:00 직행)을 우회한다. 다른 변형(rsi/공시)엔 영향 없음.
                    if 9 * 60 <= now_min < 15 * 60 + 30:
                        await asyncio.sleep(60)
                        continue
                else:
                    # 09:45~10:30 — 긴급 손절 체크 + 진입 (윈도우 내 매분 재시도)
                    if _SWING_ENTRY_START_MIN <= now_min < _SWING_ENTRY_END_MIN:
                        if self._entry_attempted_today != today:
                            # 그날 첫 사이클에만 긴급 손절 체크 (반복 호출 방지)
                            await self._check_emergency_stop()
                        await self._conditional_entry()
                        self._entry_attempted_today = today

                    # 14:00~14:05 — 보유 종목 청산 체크
                    if hour == 14 and minute < 5:
                        await self._check_exits()
                        await asyncio.sleep(300)
                        continue

                    # 윈도우(10:30) 종료 후 — 당일 시도했으나 미진입한 후보 소진.
                    # capital_block(고가주) 등으로 진입 실패한 후보가 다음 영업일까지
                    # 살아남아 공시 신호와 무관한 시점에 늦게 매수되는 것을 막는다.
                    if (
                        now_min >= _SWING_ENTRY_END_MIN
                        and self._entry_attempted_today == today
                        and self._entry_expired_today != today
                    ):
                        await self._expire_unentered_candidates()
                        self._entry_expired_today = today

                # 활성 시간대 외 → 다음 활성 시간까지 sleep
                # 활성: 09:45~10:00 (진입), 14:00~14:10 (청산), 15:40~16:05 (분석)
                t = hour * 60 + minute
                if t >= 10 * 60 and t < 14 * 60:
                    from app.common.market.hours import seconds_until_kst

                    wait = seconds_until_kst(14, 0)
                    logger.info(
                        "활성 시간 대기",
                        strategy_type=self._strategy_type,
                        next_active="14:00",
                        wait_minutes=round(wait / 60),
                    )
                    await asyncio.sleep(wait)
                    continue
                if t > 14 * 60 + 10 and t < 15 * 60 + 40:
                    from app.common.market.hours import seconds_until_kst

                    wait = seconds_until_kst(15, 40)
                    logger.info(
                        "활성 시간 대기",
                        strategy_type=self._strategy_type,
                        next_active="15:40",
                        wait_minutes=round(wait / 60),
                    )
                    await asyncio.sleep(wait)
                    continue
                if t >= 16 * 60 + 5:
                    from app.common.market.hours import seconds_until_kst

                    wait = seconds_until_kst(9, 0)
                    logger.info(
                        "장외 시간, 다음 장까지 대기", strategy_type=self._strategy_type, wait_minutes=round(wait / 60)
                    )
                    await asyncio.sleep(wait)
                    continue
                if t < 9 * 60:
                    from app.common.market.hours import seconds_until_kst

                    wait = seconds_until_kst(9, 0)
                    logger.info("장 시작 대기", strategy_type=self._strategy_type, wait_minutes=round(wait / 60))
                    await asyncio.sleep(wait)
                    continue

                await asyncio.sleep(60)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("스윙 엔진 오류", strategy=self._strategy_type, error=str(e))
                await asyncio.sleep(60)

    async def _catchup_entry_on_start(self) -> None:
        """늦은 컨테이너 시작/재기동으로 매수 윈도우(09:45~10:30) 를 놓친 경우의 보정.

        조건: 영업일 + 09:45 ≤ 현재 시각 < 12:00 + 그 날 진입 시도 안 함.
        12:00 이후 시작은 갭 흡수 의미가 사라져 catchup 하지 않고 다음 날로 이월
        (entered_at NULL 후보는 _conditional_entry SQL 에 날짜 조건이 없어
        다음 날 윈도우에서도 자연스럽게 잡힘).
        """
        now_kst = datetime.now(KST)
        if not is_kr_business_day(now_kst):
            return
        today = now_kst.strftime("%Y-%m-%d")
        if self._entry_attempted_today == today:
            return  # 이미 그날 시도됨
        now_min = now_kst.hour * 60 + now_kst.minute
        if not (_SWING_ENTRY_START_MIN <= now_min < _SWING_CATCHUP_END_MIN):
            return  # 정상 시작 (<09:45) 또는 너무 늦음 (≥12:00)

        is_within_window = now_min < _SWING_ENTRY_END_MIN
        logger.info(
            "스윙 catchup 매수 시도",
            strategy_type=self._strategy_type,
            time=now_kst.strftime("%H:%M"),
            within_window=is_within_window,
        )
        if self._is_rsi_momentum:
            await self._rsi_momentum_entry()
        elif self._is_ma20_pullback:
            await self._ma20_pullback_entry()
        else:
            await self._check_emergency_stop()
            await self._conditional_entry()
        self._entry_attempted_today = today

    # ── 분석 ──────────────────────────────────────────────

    async def _daily_analysis(self) -> None:
        if self._is_rsi_momentum:
            await self._rsi_momentum_scan()
            return
        if self._is_ma20_pullback:
            await self._ma20_pullback_scan()
            return

        from app.worker.trading.strategy.swing.disclosure_scan_service import DisclosureScanService

        kis_stock = await self._get_kis_stock()
        await DisclosureScanService(
            self._db,
            self._cfg,
            trading_mode=self._trading_mode,
            kis_stock=kis_stock,
        ).run()

    # ── RSI 모멘텀 스캔/진입/청산 ─────────────────────────

    async def _rsi_momentum_scan(self) -> None:
        """RSI 과매도 + 모멘텀 스코어 스캔 — 장 마감 후 (15:40~)"""
        from app.worker.trading.strategy.swing.rsi_scan_service import RsiMomentumScanService

        svc = RsiMomentumScanService(self._db, self._redis, self._cfg)
        candidates = await svc.run()
        # 시장 레짐 캐시 갱신
        if candidates:
            self._rsi_market_regime = svc._market_regime
            self._rsi_regime_date = datetime.now(KST).strftime("%Y-%m-%d")

    async def _ma20_pullback_scan(self) -> None:
        """MA20 ±2% + 양봉 반등 + 거래량 1.3× 스캔 — 장 마감 후 (15:40~).

        백테스트 shadow_vpvr_strategies.entry_ma20_pullback 룰 운영 적용.
        """
        from app.worker.trading.strategy.swing.ma20_pullback_scan_service import (
            Ma20PullbackScanService,
        )

        svc = Ma20PullbackScanService(self._db, self._redis, self._cfg)
        await svc.run()

    async def _ma20_pullback_entry(self) -> None:
        """MA20 눌림목 진입 — _rsi_momentum_entry를 [MA20눌림목] 태그로 재사용."""
        await self._rsi_momentum_entry(
            candidate_tag="[MA20눌림목]",
            trade_reason="MA20눌림목",
        )

    async def _get_vkospi(self, kis_stock: "KisDomesticStock") -> float | None:
        """VKOSPI(코스피변동성지수) 현재값 조회. 실패 시 None 반환."""
        try:
            # VKOSPI: KIS API 지수 종목코드 001S8000
            price = await kis_stock.get_price("001S8000")
            return float(price.current_price) if price and price.current_price else None
        except Exception:
            return None

    async def _rsi_momentum_entry(
        self,
        candidate_tag: str = "[RSI모멘텀",
        trade_reason: str = "RSI모멘텀",
    ) -> None:
        """일봉 스윙 신호 후보 진입 — 09:45~10:30 윈도우.

        Disclosure.report_nm에 candidate_tag가 포함된 후보를 가져와 매수한다.
        RSI 모멘텀(default)과 MA20 눌림목(swing_ma20_pullback)이 동일 진입 흐름을 공유.

        시장 레짐 분기는 _rsi_market_regime 캐시 기반 — RSI 스캔에서만 채워지므로
        MA20 호출 시에는 항상 'normal' → multiplier=1.0 (보수 동작).

        jabberw0ckee 전략 적용 (RSI 호출 경로):
          - 시장 레짐이 crisis면 진입 보류
          - elevated면 포지션 축소(50%)
          - normal이면 풀 포지션
        """
        stale_cutoff = datetime.now(timezone.utc) - timedelta(days=_SWING_MAX_CANDIDATE_AGE_DAYS)
        candidates = (
            (
                await self._db.execute(
                    select(Disclosure)
                    .where(
                        Disclosure.is_actionable == True,  # noqa: E712
                        Disclosure.is_representative == True,  # noqa: E712
                        Disclosure.entered_at.is_(None),
                        Disclosure.created_at >= stale_cutoff,
                        Disclosure.trading_mode == self._trading_mode,
                    )
                    .order_by(Disclosure.ai_score.desc())
                )
            )
            .scalars()
            .all()
        )

        # candidate_tag로 후보 필터 (RSI 또는 MA20 등 스윙 일봉 신호 식별)
        rsi_candidates = [c for c in candidates if c.report_nm and candidate_tag in c.report_nm]
        if not rsi_candidates:
            return

        max_holdings = self._cfg["max_holdings"]
        if (await self._portfolio.get_holdings_count()) >= max_holdings:
            return

        # 시장 레짐 체크 — RSI 모멘텀 전용. RSI 스캔만 _rsi_regime_date를 채우므로
        # 당일 미평가면 보수적 "elevated"로 강등한다. MA20 눌림목은 레짐 평가를 하지
        # 않으므로 강등 대상에서 제외 → 항상 'normal'(multiplier=1.0, 전략자본 full 배분).
        today = datetime.now(KST).strftime("%Y-%m-%d")
        if self._is_rsi_momentum and self._rsi_regime_date != today:
            # 오늘 레짐 미평가 → 보수적 "elevated" 가정
            self._rsi_market_regime = "elevated"

        if self._rsi_market_regime == "crisis":
            logger.info("RSI 모멘텀 진입 보류 — 시장 레짐 crisis", strategy=self._strategy_type)
            return

        position_multiplier = 0.5 if self._rsi_market_regime == "elevated" else 1.0

        # 방안 A: 점수 비례 정규화로 전략자본 100% 배분 (regime multiplier 반영)
        batch_allocations: dict[str, int] = {}
        if self._capital_manager:
            weights_rsi: list[tuple[str, float]] = []
            for candidate in rsi_candidates:
                score = candidate.entry_score or candidate.ai_score or 50
                if score >= self._ps_tier_max_threshold:
                    w = self._ps_max_ratio
                elif score >= self._ps_tier_base_threshold:
                    w = self._ps_base_ratio
                else:
                    w = self._ps_min_ratio
                weights_rsi.append((candidate.stock_code, w * position_multiplier))
            batch_allocations = await self._capital_manager.allocate_batch(self._strategy_type, weights_rsi)

        for candidate in rsi_candidates:
            # 매번 재조회: KIS sync 등 외부 갱신과의 격차 해소
            current_holdings = await self._portfolio.get_holdings_count()
            if current_holdings >= max_holdings:
                await record_entry_detail(
                    self._db,
                    stock_code=candidate.stock_code,
                    stock_name=candidate.corp_name,
                    strategy_type=self._strategy_type,
                    phase="max_holdings_block",
                    trading_mode=self._trading_mode,
                    block_reason=f"최대 보유 종목 수 제한({max_holdings}개) 도달",
                )
                break

            existing = await self._portfolio.get_holding(candidate.stock_code)
            if existing:
                await record_entry_detail(
                    self._db,
                    stock_code=candidate.stock_code,
                    stock_name=candidate.corp_name,
                    strategy_type=self._strategy_type,
                    phase="already_holding",
                    trading_mode=self._trading_mode,
                    block_reason="이미 보유 중",
                )
                continue

            try:
                kis_stock = await self._get_kis_stock()
                price_data = await kis_stock.get_price(candidate.stock_code)
                current_price = price_data.current_price
                if current_price <= 0:
                    await record_entry_detail(
                        self._db,
                        stock_code=candidate.stock_code,
                        stock_name=candidate.corp_name,
                        strategy_type=self._strategy_type,
                        phase="price_block",
                        trading_mode=self._trading_mode,
                        block_reason="현재가 조회 실패",
                    )
                    continue

                # RSI 모멘텀 진입 품질 체크: 갭다운(-3% 이상)이면 차단
                change_price = getattr(price_data, "change_price", 0)
                prev_close = current_price - change_price
                if prev_close > 0:
                    gap_pct = (current_price - prev_close) / prev_close
                    if gap_pct < -0.03:
                        logger.info(
                            "RSI 모멘텀 갭다운 차단",
                            strategy=self._strategy_type,
                            stock_code=candidate.stock_code,
                            gap=f"{gap_pct:.1%}",
                        )
                        await record_entry_detail(
                            self._db,
                            stock_code=candidate.stock_code,
                            stock_name=candidate.corp_name,
                            strategy_type=self._strategy_type,
                            phase="quality_block",
                            trading_mode=self._trading_mode,
                            block_reason=f"갭다운 차단 gap={gap_pct:.1%}",
                            price_at_event=current_price,
                        )
                        continue

                # 포지션 크기 결정 — 3-tier 스코어 연동 + 레짐 조정
                score = candidate.entry_score or candidate.ai_score or 50
                if score >= self._ps_tier_max_threshold:
                    position_ratio = self._ps_max_ratio
                    ps_tier = "large"
                elif score >= self._ps_tier_base_threshold:
                    position_ratio = self._ps_base_ratio
                    ps_tier = "base"
                else:
                    position_ratio = self._ps_min_ratio
                    ps_tier = "small"
                position_ratio *= position_multiplier
                logger.info(
                    "포지션 사이징",
                    tier=ps_tier,
                    ratio=position_ratio,
                    score=score,
                    stock_code=candidate.stock_code,
                    strategy=self._strategy_type,
                )

                if self._capital_manager:
                    allocated = batch_allocations.get(candidate.stock_code, 0)
                    quantity = allocated // current_price if current_price > 0 else 0
                    if quantity == 0:
                        logger.info(
                            "가용자금 부족",
                            stock_code=candidate.stock_code,
                            allocated=allocated,
                            price=current_price,
                            strategy=self._strategy_type,
                        )
                        await record_entry_detail(
                            self._db,
                            stock_code=candidate.stock_code,
                            stock_name=candidate.corp_name,
                            strategy_type=self._strategy_type,
                            phase="capital_block",
                            trading_mode=self._trading_mode,
                            block_reason=f"배분액={allocated:,}<price={current_price:,}",
                            price_at_event=current_price,
                        )
                        continue
                    total_asset = await self._portfolio.get_total_asset()
                else:
                    from app.config import settings as _settings

                    total_asset = await self._portfolio.get_total_asset()
                    if total_asset <= 0:
                        total_asset = _settings.default_initial_capital
                    max_amount = int(total_asset * position_ratio)
                    quantity = max(1, max_amount // current_price)

                if self._capital_manager:
                    risk_total_asset = self._capital_manager.get_allocated_capital(self._strategy_type)
                else:
                    risk_total_asset = total_asset

                if self._risk_manager:
                    is_ok, reason = self._risk_manager.check_can_trade(
                        candidate.stock_code,
                        current_price * quantity,
                        risk_total_asset,
                        current_holdings,
                    )
                    if not is_ok:
                        logger.warning(
                            "RSI 모멘텀 리스크 거부",
                            strategy=self._strategy_type,
                            stock_code=candidate.stock_code,
                            reason=reason,
                        )
                        await record_entry_detail(
                            self._db,
                            stock_code=candidate.stock_code,
                            stock_name=candidate.corp_name,
                            strategy_type=self._strategy_type,
                            phase="risk_block",
                            trading_mode=self._trading_mode,
                            block_reason=reason,
                            price_at_event=current_price,
                        )
                        continue

                # 사전 예약: 다른 전략의 동시 매수와의 race 차단
                reserve_amount = quantity * current_price
                reserved_ok = True
                if self._capital_manager and reserve_amount > 0:
                    reserved_ok = await self._capital_manager.try_reserve(self._strategy_type, reserve_amount)
                if not reserved_ok:
                    logger.info(
                        "RSI 모멘텀 사전 예약 실패",
                        stock_code=candidate.stock_code,
                        reserve_amount=reserve_amount,
                        strategy=self._strategy_type,
                    )
                    await record_entry_detail(
                        self._db,
                        stock_code=candidate.stock_code,
                        stock_name=candidate.corp_name,
                        strategy_type=self._strategy_type,
                        phase="capital_block",
                        trading_mode=self._trading_mode,
                        block_reason=f"사전 예약 거절(reserve={reserve_amount:,})",
                        price_at_event=current_price,
                    )
                    continue

                trade = await self._execute_buy(
                    candidate.stock_code,
                    quantity,
                    0,
                    estimated_price=current_price,
                    stock_name=candidate.corp_name,
                    trade_reason=trade_reason,
                )
                if trade.status in BUY_SUCCESS_STATUSES:
                    await self._portfolio.update_after_buy(
                        candidate.stock_code,
                        candidate.corp_name,
                        trade.quantity,
                        trade.price,
                    )
                    # 사전 예약과 실 체결 금액 차이 보정
                    if self._capital_manager:
                        actual_amount = trade.price * trade.quantity
                        diff = actual_amount - reserve_amount
                        if diff > 0:
                            await self._capital_manager.reserve(self._strategy_type, diff)
                        elif diff < 0:
                            await self._capital_manager.release(self._strategy_type, -diff)
                    if self._risk_manager:
                        self._risk_manager.record_trade(
                            candidate.stock_code,
                            trade.total_amount,
                            total_asset=risk_total_asset,
                        )
                    candidate.entered_at = datetime.now(timezone.utc)
                    candidate.entered_price = current_price
                    candidate.exit_due_at = _add_business_days(
                        datetime.now(timezone.utc),
                        self._cfg.get("max_hold_days", 10),
                    )
                    await self._db.commit()

                    regime_tag = f"(레짐:{self._rsi_market_regime})" if self._rsi_market_regime != "normal" else ""
                    logger.info(
                        "RSI 모멘텀 매수 체결",
                        strategy=self._strategy_type,
                        stock_code=candidate.stock_code,
                        name=candidate.corp_name,
                        quantity=quantity,
                        price=current_price,
                        position_ratio=position_ratio,
                        regime=self._rsi_market_regime,
                    )
                    await send_telegram(
                        f"[{trade_reason} 매수{regime_tag}] {candidate.corp_name}({candidate.stock_code})\n"
                        f"  수량: {quantity:,}주 | 가격: {current_price:,}원\n"
                        f"  점수: {score}/100 | 포지션: {position_ratio:.0%}\n"
                        f"  {candidate.report_nm[:50]}"
                    )
                    await record_entry_detail(
                        self._db,
                        stock_code=candidate.stock_code,
                        stock_name=candidate.corp_name,
                        strategy_type=self._strategy_type,
                        phase="entry",
                        trading_mode=self._trading_mode,
                        detail=f"매수 체결 qty={trade.quantity} price={trade.price}",
                        price_at_event=trade.price,
                        score=score,
                    )
                    # current_holdings 는 다음 iteration 시작 시 재조회 — 로컬 +1 불필요
                else:
                    # 매수 실패 → 사전 예약 롤백
                    if self._capital_manager and reserve_amount > 0:
                        await self._capital_manager.release(self._strategy_type, reserve_amount)
                    await record_entry_detail(
                        self._db,
                        stock_code=candidate.stock_code,
                        stock_name=candidate.corp_name,
                        strategy_type=self._strategy_type,
                        phase="entry_rejected",
                        trading_mode=self._trading_mode,
                        block_reason=f"주문 실패 status={trade.status}",
                        price_at_event=current_price,
                    )
            except Exception as e:
                # 예외 → 사전 예약이 있었다면 롤백
                if self._capital_manager and "reserve_amount" in locals() and reserve_amount > 0 and reserved_ok:
                    try:
                        await self._capital_manager.release(self._strategy_type, reserve_amount)
                    except Exception:
                        pass
                logger.error(
                    "RSI 모멘텀 매수 실패",
                    strategy=self._strategy_type,
                    stock_code=candidate.stock_code,
                    error=str(e),
                )
                await record_entry_detail(
                    self._db,
                    stock_code=candidate.stock_code,
                    stock_name=candidate.corp_name,
                    strategy_type=self._strategy_type,
                    phase="entry_rejected",
                    trading_mode=self._trading_mode,
                    block_reason=f"예외: {str(e)[:100]}",
                )

    async def _rsi_momentum_check_exits(self) -> None:
        """RSI 모멘텀 청산 체크 — 매일 14:00~14:10

        청산 우선순위:
          1. 익절: +take_profit_pct (기본 3%)
          2. 볼린저 상단 터치 (secondary TP)
          3. RSI ≥ 70 (평균회귀 완료)
          4. Soft Stop: -5% 이상 손실
          5. 최대 보유일 초과
        """
        holdings = await self._portfolio.get_holdings()
        rsi_holdings = []
        for h in holdings:
            if self._is_sell_pending(h.stock_code):
                continue
            # RSI 모멘텀 포지션만 필터 (disclosure 태그 확인)
            disclosure = (
                await self._db.execute(
                    select(Disclosure)
                    .where(
                        Disclosure.stock_code == h.stock_code,
                        Disclosure.entered_at.isnot(None),
                        Disclosure.report_nm.like("%RSI모멘텀%"),
                        Disclosure.trading_mode == self._trading_mode,
                    )
                    .order_by(Disclosure.entered_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if disclosure:
                rsi_holdings.append((h, disclosure))

        take_profit = self._cfg.get("take_profit_pct", 0.03)
        soft_stop = self._cfg.get("soft_stop_pct", -0.05)
        max_hold_days = self._cfg.get("max_hold_days", 10)

        for h, disclosure in rsi_holdings:
            if self._is_sell_pending(h.stock_code):
                continue
            buy_trade = (
                await self._db.execute(
                    select(Trade)
                    .where(
                        and_(
                            Trade.stock_code == h.stock_code,
                            Trade.side == "buy",
                            Trade.status.in_(["filled", "simulated", "unconfirmed"]),
                            Trade.trading_mode == self._trading_mode,
                        )
                    )
                    .order_by(func.coalesce(Trade.executed_at, Trade.created_at).desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            entry_time = _trade_time(buy_trade) if buy_trade else h.created_at
            days_held = _business_days_between(entry_time, datetime.now(timezone.utc))

            try:
                kis_stock = await self._get_kis_stock()
                price_data = await kis_stock.get_price(h.stock_code)
                current_price = price_data.current_price
                if current_price <= 0:
                    continue

                pnl_pct = (current_price - h.average_buy_price) / h.average_buy_price
                sell_reason: str | None = None

                # 1. TP (+3%)
                if pnl_pct >= take_profit:
                    sell_reason = f"RSI모멘텀 익절 ({pnl_pct:+.1%})"

                # 2. 볼린저 상단 터치 (secondary TP)
                if not sell_reason:
                    try:
                        daily_prices = await kis_stock.get_daily_price(h.stock_code, period="D")
                        if daily_prices and len(daily_prices) >= 20:
                            closes = [float(c.close_price) for c in daily_prices]
                            from app.worker.trading.strategy._shared.indicators.bollinger import BollingerBandIndicator

                            bb = BollingerBandIndicator(period=20)
                            bb_result = bb.calculate(closes)
                            bb_upper = bb_result.get("upper")
                            if self._bollinger_upper_exit and bb_upper and current_price >= bb_upper * 0.99:
                                sell_reason = f"볼린저 상단 도달 ({pnl_pct:+.1%}, BB상단={bb_upper:,.0f})"

                            # 3. RSI ≥ rsi_exit_threshold (평균회귀 완료)
                            if not sell_reason:
                                from app.worker.trading.strategy._shared.indicators.rsi import RsiIndicator

                                rsi_ind = RsiIndicator(period=14)
                                rsi_result = rsi_ind.calculate(closes)
                                rsi_now = rsi_result.get("rsi")
                                if rsi_now and rsi_now >= self._rsi_exit_threshold and pnl_pct >= 0:
                                    sell_reason = f"RSI 평균회귀 완료 ({rsi_now:.1f}, {pnl_pct:+.1%})"
                    except Exception:
                        pass  # 일봉 조회 실패 시 skip

                # 4. Soft Stop
                if not sell_reason and pnl_pct <= soft_stop:
                    sell_reason = f"RSI모멘텀 손절 ({pnl_pct:+.1%})"

                # 5. 최대 보유일
                if not sell_reason and days_held >= max_hold_days:
                    sell_reason = f"RSI모멘텀 기간만료 ({days_held}거래일)"

                if sell_reason:
                    trade = await self._execute_sell(
                        h.stock_code,
                        h.quantity,
                        0,
                        estimated_price=current_price,
                        stock_name=h.stock_name,
                        trade_reason=sell_reason[:64],
                    )
                    if trade.status in SELL_SUCCESS_STATUSES:
                        self._mark_sell_pending(h.stock_code)
                        if self._capital_manager:
                            await self._capital_manager.release(self._strategy_type, trade.price * trade.quantity)
                        if self._risk_manager:
                            from app.worker.trading.executor.risk_manager import calculate_net_profit

                            profit = calculate_net_profit(
                                float(h.average_buy_price),
                                float(trade.price),
                                trade.quantity,
                            )
                            total_asset = await self._portfolio.get_total_asset()
                            self._risk_manager.record_trade(h.stock_code, trade.total_amount, profit, total_asset)
                        pnl_sign = "+" if pnl_pct >= 0 else ""
                        logger.info(
                            "RSI 모멘텀 청산",
                            strategy=self._strategy_type,
                            stock_code=h.stock_code,
                            reason=sell_reason,
                            pnl=f"{pnl_pct:.1%}",
                        )
                        await send_telegram(
                            f"[RSI모멘텀 매도] {h.stock_code}\n"
                            f"  수량: {h.quantity:,}주 | 가격: {current_price:,}원\n"
                            f"  수익률: {pnl_sign}{pnl_pct:.2%} | 보유: {days_held}거래일\n"
                            f"  사유: {sell_reason}"
                        )
            except Exception as e:
                logger.error(
                    "RSI 모멘텀 청산 체크 실패",
                    strategy=self._strategy_type,
                    stock_code=h.stock_code,
                    error=str(e),
                )

    # ── 진입 품질 검사 ────────────────────────────────────

    async def _entry_quality_check(
        self,
        candidate: "Disclosure",
        price_data: object,
        kis_stock: KisDomesticStock,
    ) -> tuple[bool, str]:
        """진입 품질 5단계 검사. (통과 여부, 차단 사유) 반환."""
        current_price: int = getattr(price_data, "current_price", 0)
        open_price: int = getattr(price_data, "open_price", 0)
        high_price: int = getattr(price_data, "high_price", 0)
        change_price: int = getattr(price_data, "change_price", 0)
        trading_value: int = getattr(price_data, "trading_value", 0)

        prev_close = current_price - change_price

        # ① 갭 필터 — 이벤트 타입별 허용 상한
        event_type = candidate.event_type or "other"
        gap_limit = _GAP_LIMITS_BY_EVENT.get(event_type, self._cfg["gap_limit_pct"])
        if prev_close > 0:
            gap_pct = (current_price - prev_close) / prev_close
            if gap_pct >= gap_limit:
                return False, f"갭 과열 {gap_pct:.1%} (한도 {gap_limit:.0%}, {event_type})"
            if gap_pct < -0.03:
                return False, f"약세 시초 {gap_pct:.1%}"

        # ② 시초가 유지 — 시가 대비 -2% 이상 하락 차단
        if open_price > 0:
            open_drop = (current_price - open_price) / open_price
            if open_drop < -0.02:
                return False, f"시초 대비 하락 {open_drop:.1%}"

        # ③ 당일 고점 이탈 — 고점 대비 12% 이상 하락은 추격 실패 신호
        if high_price > 0:
            high_drop = (high_price - current_price) / high_price
            if high_drop > 0.12:
                return False, f"고점 대비 급락 {high_drop:.1%}"

        # ④ 거래대금 — 코스피 10억, 코스닥 3억 최소
        min_tv = 1_000_000_000 if candidate.corp_cls == "Y" else 300_000_000
        if trading_value > 0 and trading_value < min_tv:
            return False, f"거래대금 부족 {trading_value // 100_000_000}억 (최소 {min_tv // 100_000_000}억)"

        # ⑤ 호가 스프레드 — 매도1호가/매수1호가 스프레드 2% 초과는 유동성 불량
        try:
            asking = await kis_stock.get_asking_price(candidate.stock_code)
            if asking.ask_prices and asking.bid_prices and asking.bid_prices[0] > 0:
                spread = (asking.ask_prices[0] - asking.bid_prices[0]) / asking.bid_prices[0]
                if spread > 0.02:
                    return False, f"호가 스프레드 과다 {spread:.2%}"
        except Exception:
            pass  # 조회 실패 시 필터 미적용

        # ⑥ 분봉 모멘텀 — 최근 3분봉 중 양봉 2개 이상
        #    예외: 거래대금이 최소 기준의 2배 이상이면 강한 관심으로 판단해 통과
        if trading_value < min_tv * 2:
            try:
                candles = await kis_stock.get_minute_chart(candidate.stock_code)
                recent = [c for c in candles if c.close_price > 0 and c.open_price > 0][:3]
                if len(recent) >= 3:
                    up_count = sum(1 for c in recent if c.close_price >= c.open_price)
                    if up_count < 2:
                        return False, f"분봉 하락 추세 (양봉 {up_count}/3)"
            except Exception:
                pass  # 조회 실패 시 필터 미적용

        return True, ""

    # ── 진입 ──────────────────────────────────────────────

    async def _conditional_entry(self) -> None:
        """조건부 진입: 갭 체크 + 초기 강도 확인 (익일 09:45 단일 매수)."""
        stale_cutoff = datetime.now(timezone.utc) - timedelta(days=_SWING_MAX_CANDIDATE_AGE_DAYS)
        candidates = (
            (
                await self._db.execute(
                    select(Disclosure)
                    .where(
                        Disclosure.is_actionable == True,  # noqa: E712
                        Disclosure.is_representative == True,  # noqa: E712
                        Disclosure.entered_at.is_(None),
                        Disclosure.created_at >= stale_cutoff,
                        Disclosure.trading_mode == self._trading_mode,
                    )
                    .order_by(Disclosure.ai_score.desc())
                )
            )
            .scalars()
            .all()
        )

        # 정규 스윙(공시)은 순수 DART 공시만 매수한다. is_representative 풀에는 다른 전략의
        # 합성 후보(swing_rsi_momentum=[RSI모멘텀], swing_ma20_pullback=[MA20눌림목], 그리고
        # group1의 closing/breakout/pullback)도 섞여 있어, 같은 09:45 윈도우에서 정규 스윙이
        # 이들을 가로채면 해당 전략이 자기 거래를 못 남긴다. _extract_strategy_type 으로
        # "swing"(=태그/prefix 없는 순수 DART)만 남긴다.
        from app.worker.trading.executor.entry_selector import _extract_strategy_type

        candidates = [c for c in candidates if _extract_strategy_type(c) == "swing"]

        if not candidates:
            return

        max_holdings = self._cfg["max_holdings"]
        if (await self._portfolio.get_holdings_count()) >= max_holdings:
            return

        # 방안 A: 점수 비례 정규화로 전략자본 100% 배분
        batch_allocations: dict[str, int] = {}
        if self._capital_manager:
            weights_sw: list[tuple[str, float]] = []
            for candidate in candidates:
                score = candidate.entry_score or candidate.ai_score or 50
                if score >= self._ps_tier_max_threshold:
                    w = self._ps_max_ratio
                elif score >= self._ps_tier_base_threshold:
                    w = self._ps_base_ratio
                else:
                    w = self._ps_min_ratio
                weights_sw.append((candidate.stock_code, w))
            batch_allocations = await self._capital_manager.allocate_batch(self._strategy_type, weights_sw)

        for candidate in candidates:
            # 매번 재조회: KIS sync 등 외부 갱신과의 격차 해소
            current_holdings = await self._portfolio.get_holdings_count()
            if current_holdings >= max_holdings:
                await record_entry_detail(
                    self._db,
                    stock_code=candidate.stock_code,
                    stock_name=candidate.corp_name,
                    strategy_type=self._strategy_type,
                    phase="max_holdings_block",
                    trading_mode=self._trading_mode,
                    block_reason=f"최대 보유 종목 수 제한({max_holdings}개) 도달",
                )
                break

            existing = await self._portfolio.get_holding(candidate.stock_code)
            if existing:
                await record_entry_detail(
                    self._db,
                    stock_code=candidate.stock_code,
                    stock_name=candidate.corp_name,
                    strategy_type=self._strategy_type,
                    phase="already_holding",
                    trading_mode=self._trading_mode,
                    block_reason="이미 보유 중",
                )
                continue

            try:
                kis_stock = await self._get_kis_stock()
                price_data = await kis_stock.get_price(candidate.stock_code)
                current_price = price_data.current_price
                if current_price <= 0:
                    await record_entry_detail(
                        self._db,
                        stock_code=candidate.stock_code,
                        stock_name=candidate.corp_name,
                        strategy_type=self._strategy_type,
                        phase="price_block",
                        trading_mode=self._trading_mode,
                        block_reason="현재가 조회 실패",
                    )
                    continue

                passed, block_reason = await self._entry_quality_check(candidate, price_data, kis_stock)
                if not passed:
                    logger.info(
                        "진입 품질 차단",
                        strategy=self._strategy_type,
                        stock_code=candidate.stock_code,
                        reason=block_reason,
                    )
                    await record_entry_detail(
                        self._db,
                        stock_code=candidate.stock_code,
                        stock_name=candidate.corp_name,
                        strategy_type=self._strategy_type,
                        phase="quality_block",
                        trading_mode=self._trading_mode,
                        block_reason=block_reason,
                        price_at_event=current_price,
                    )
                    continue

                # final_score 연동 3-tier 포지션 크기
                score = candidate.entry_score or candidate.ai_score or 50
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
                    stock_code=candidate.stock_code,
                    strategy=self._strategy_type,
                )

                if self._capital_manager:
                    allocated = batch_allocations.get(candidate.stock_code, 0)
                    quantity = allocated // current_price if current_price > 0 else 0
                    if quantity == 0:
                        logger.info(
                            "가용자금 부족 (추가매수)",
                            stock_code=candidate.stock_code,
                            allocated=allocated,
                            price=current_price,
                            strategy=self._strategy_type,
                        )
                        await record_entry_detail(
                            self._db,
                            stock_code=candidate.stock_code,
                            stock_name=candidate.corp_name,
                            strategy_type=self._strategy_type,
                            phase="capital_block",
                            trading_mode=self._trading_mode,
                            block_reason=f"배분액={allocated:,}<price={current_price:,}",
                            price_at_event=current_price,
                        )
                        continue
                    total_asset = await self._portfolio.get_total_asset()
                else:
                    total_asset = await self._portfolio.get_total_asset()
                    if total_asset <= 0:
                        total_asset = settings.default_initial_capital
                    max_amount = int(total_asset * position_ratio)
                    quantity = max(1, max_amount // current_price)

                if self._capital_manager:
                    risk_total_asset = self._capital_manager.get_allocated_capital(self._strategy_type)
                else:
                    risk_total_asset = total_asset

                # 리스크 체크
                if self._risk_manager:
                    order_amount = current_price * quantity
                    is_ok, reason = self._risk_manager.check_can_trade(
                        candidate.stock_code,
                        order_amount,
                        risk_total_asset,
                        current_holdings,
                    )
                    if not is_ok:
                        logger.warning(
                            "스윙 리스크 거부",
                            strategy=self._strategy_type,
                            stock_code=candidate.stock_code,
                            reason=reason,
                        )
                        await record_entry_detail(
                            self._db,
                            stock_code=candidate.stock_code,
                            stock_name=candidate.corp_name,
                            strategy_type=self._strategy_type,
                            phase="risk_block",
                            trading_mode=self._trading_mode,
                            block_reason=reason,
                            price_at_event=current_price,
                        )
                        continue

                # 사전 예약: 다른 전략의 동시 매수와의 race 차단
                reserve_amount = quantity * current_price
                reserved_ok = True
                if self._capital_manager and reserve_amount > 0:
                    reserved_ok = await self._capital_manager.try_reserve(self._strategy_type, reserve_amount)
                if not reserved_ok:
                    logger.info(
                        "스윙 사전 예약 실패",
                        stock_code=candidate.stock_code,
                        reserve_amount=reserve_amount,
                        strategy=self._strategy_type,
                    )
                    await record_entry_detail(
                        self._db,
                        stock_code=candidate.stock_code,
                        stock_name=candidate.corp_name,
                        strategy_type=self._strategy_type,
                        phase="capital_block",
                        trading_mode=self._trading_mode,
                        block_reason=f"사전 예약 거절(reserve={reserve_amount:,})",
                        price_at_event=current_price,
                    )
                    continue

                trade = await self._execute_buy(
                    candidate.stock_code,
                    quantity,
                    0,
                    estimated_price=current_price,
                    stock_name=candidate.corp_name,
                    trade_reason=(candidate.report_nm or candidate.event_type or "공시")[:64],
                )
                if trade.status in BUY_SUCCESS_STATUSES:
                    await self._portfolio.update_after_buy(
                        candidate.stock_code,
                        candidate.corp_name,
                        trade.quantity,
                        trade.price,
                    )
                    # 사전 예약과 실 체결 금액 차이 보정
                    if self._capital_manager:
                        actual_amount = trade.price * trade.quantity
                        diff = actual_amount - reserve_amount
                        if diff > 0:
                            await self._capital_manager.reserve(self._strategy_type, diff)
                        elif diff < 0:
                            await self._capital_manager.release(self._strategy_type, -diff)
                    if self._risk_manager:
                        self._risk_manager.record_trade(
                            candidate.stock_code,
                            trade.total_amount,
                            total_asset=risk_total_asset,
                        )

                    # 이벤트 타입별 보유 만기 계산
                    event_type = candidate.event_type or "other"
                    hold_days_map = {"earnings": 10, "contract": 15, "buyback": 7, "approval": 10, "other": 5}
                    max_days = hold_days_map.get(event_type, 10)
                    candidate.entered_at = datetime.now(timezone.utc)
                    candidate.entered_price = current_price
                    candidate.exit_due_at = _add_business_days(datetime.now(timezone.utc), max_days)
                    await self._db.commit()

                    exit_due_str = (
                        candidate.exit_due_at.astimezone(KST).strftime("%m/%d") if candidate.exit_due_at else "-"
                    )
                    logger.info(
                        "스윙 매수 체결",
                        strategy=self._strategy_type,
                        stock_code=candidate.stock_code,
                        name=candidate.corp_name,
                        quantity=quantity,
                        price=current_price,
                        position_ratio=position_ratio,
                        event_type=event_type,
                        exit_due=exit_due_str,
                    )
                    entry_label = "[스윙 매수]"
                    await send_telegram(
                        f"{entry_label} {candidate.corp_name}({candidate.stock_code})\n"
                        f"  수량: {quantity:,}주 | 가격: {current_price:,}원\n"
                        f"  유형: {event_type} | 점수: {score}/100\n"
                        f"  만기: {exit_due_str} ({max_days}거래일)\n"
                        f"  사유: {candidate.report_nm[:40]}"
                    )
                    await record_entry_detail(
                        self._db,
                        stock_code=candidate.stock_code,
                        stock_name=candidate.corp_name,
                        strategy_type=self._strategy_type,
                        phase="entry",
                        trading_mode=self._trading_mode,
                        detail=f"매수 체결 qty={trade.quantity} price={trade.price} (후{max_days}일 만기)",
                        price_at_event=trade.price,
                        score=score,
                    )
                    # current_holdings 는 다음 iteration 시작 시 재조회 — 로컬 +1 불필요
                else:
                    # 매수 실패 → 사전 예약 롤백
                    if self._capital_manager and reserve_amount > 0:
                        await self._capital_manager.release(self._strategy_type, reserve_amount)
                    await record_entry_detail(
                        self._db,
                        stock_code=candidate.stock_code,
                        stock_name=candidate.corp_name,
                        strategy_type=self._strategy_type,
                        phase="entry_rejected",
                        trading_mode=self._trading_mode,
                        block_reason=f"주문 실패 status={trade.status}",
                        price_at_event=current_price,
                    )
            except Exception as e:
                # 예외 → 사전 예약이 있었다면 롤백
                if self._capital_manager and "reserve_amount" in locals() and reserve_amount > 0 and reserved_ok:
                    try:
                        await self._capital_manager.release(self._strategy_type, reserve_amount)
                    except Exception:
                        pass
                logger.error(
                    "스윙 매수 실패",
                    strategy=self._strategy_type,
                    stock_code=candidate.stock_code,
                    error=str(e),
                )
                await record_entry_detail(
                    self._db,
                    stock_code=candidate.stock_code,
                    stock_name=candidate.corp_name,
                    strategy_type=self._strategy_type,
                    phase="entry_rejected",
                    trading_mode=self._trading_mode,
                    block_reason=f"예외: {str(e)[:100]}",
                )

    async def _expire_unentered_candidates(self) -> None:
        """당일 매수 윈도우 종료 후, 시도했으나 미진입한 공시 후보를 소진 처리한다.

        capital_block(고가주)·quality_block 등으로 진입 실패한 후보가 다음
        영업일까지 살아남아 공시 신호와 무관한 시점에 늦게 매수되는 것을 막는다.
        오늘 0시(KST) 이전 생성분만 대상 — 오늘 스캔된 후보는 다음 영업일
        윈도우를 위해 보존한다. RSI 모멘텀 후보는 별도 경로라 제외.
        """
        today_start_utc = datetime.now(KST).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
        result = await self._db.execute(
            update(Disclosure)
            .where(
                Disclosure.is_actionable == True,  # noqa: E712
                Disclosure.is_representative == True,  # noqa: E712
                Disclosure.entered_at.is_(None),
                Disclosure.created_at < today_start_utc,
                Disclosure.trading_mode == self._trading_mode,
                Disclosure.report_nm.not_like("%RSI모멘텀%"),
            )
            .values(is_actionable=False, exclude_reason="entry_window_expired")
        )
        await self._db.commit()
        if result.rowcount:
            logger.info(
                "스윙 미진입 후보 소진",
                strategy=self._strategy_type,
                expired=result.rowcount,
            )

    # ── 청산 ──────────────────────────────────────────────

    async def _check_exits(self, emergency_stop_only: bool = False) -> None:
        holdings = await self._portfolio.get_holdings()

        stop_loss = self._cfg["stop_loss_pct"]
        take_profit = self._cfg["take_profit_pct"]
        partial_levels = self._cfg["partial_levels"]
        no_reaction_days = self._cfg["no_reaction_days"]
        max_hold_days = self._cfg["max_hold_days"]  # 하드 리미트 (disclosure 없어도 적용)

        for h in holdings:
            if self._is_sell_pending(h.stock_code):
                continue
            # 관련 disclosure에서 exit_due_at 조회
            disclosure = (
                await self._db.execute(
                    select(Disclosure)
                    .where(
                        Disclosure.stock_code == h.stock_code,
                        Disclosure.entered_at.isnot(None),
                        Disclosure.trading_mode == self._trading_mode,
                    )
                    .order_by(Disclosure.entered_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()

            buy_trade = (
                await self._db.execute(
                    select(Trade)
                    .where(
                        and_(
                            Trade.stock_code == h.stock_code,
                            Trade.side == "buy",
                            Trade.status.in_(["filled", "simulated", "unconfirmed"]),
                            Trade.trading_mode == self._trading_mode,
                        )
                    )
                    .order_by(func.coalesce(Trade.executed_at, Trade.created_at).desc())
                    .limit(1)
                )
            ).scalar_one_or_none()

            # buy_trade 없으면 holding의 created_at 기준으로 폴백
            entry_time = _trade_time(buy_trade) if buy_trade else h.created_at
            days_held = _business_days_between(entry_time, datetime.now(timezone.utc))

            try:
                kis_stock = await self._get_kis_stock()
                price_data = await kis_stock.get_price(h.stock_code)
                current_price = price_data.current_price
                if current_price <= 0:
                    continue

                pnl_pct = (current_price - h.average_buy_price) / h.average_buy_price
                sell_reason = None
                sell_ratio = 1.0
                sell_qty_override: int | None = None  # 분할익절 시 원수량 기준 명시 수량
                new_partial_done: int | None = None  # 매도 성공 후 갱신할 완료 레벨 수

                # 1. 손절
                if pnl_pct <= stop_loss:
                    sell_reason = f"손절 ({pnl_pct:.1%})"

                if emergency_stop_only:
                    # 긴급 체크는 손절만 처리
                    if not sell_reason:
                        continue
                else:
                    # 2. 무반응 정리 (N거래일 내 1% 미만 상승)
                    if not sell_reason and days_held >= no_reaction_days and pnl_pct < 0.01:
                        sell_reason = f"무반응 정리 ({days_held}거래일, {pnl_pct:.1%})"

                    # 3. 다단계 분할 익절 (원수량 기준 — 예: +1/+2/+3% 각 25%).
                    # take_profit(+5%) 이상은 분할 건너뛰고 아래 전량익절 직행(큰 갭 시 잔여
                    # 시간 노출 방지). 한 체크에서 여러 레벨 동시 충족 시 누적분 한 번에 매도.
                    if not sell_reason:
                        orig_qty = buy_trade.quantity if buy_trade else h.quantity
                        done = self._partial_levels_done.get(h.stock_code, 0)
                        partial = compute_partial_sell(pnl_pct, partial_levels, done, orig_qty, h.quantity, take_profit)
                        if partial:
                            sell_qty_override, new_partial_done = partial
                            sell_reason = f"{new_partial_done}차 분할익절 ({pnl_pct:.1%})"

                    # 4. 전량 익절
                    if not sell_reason and pnl_pct >= take_profit:
                        sell_reason = f"익절 ({pnl_pct:.1%})"

                    # 5. 공시 기반 보유 만기
                    if (
                        not sell_reason
                        and disclosure
                        and disclosure.exit_due_at
                        and datetime.now(timezone.utc) >= disclosure.exit_due_at
                    ):
                        sell_reason = f"공시 만기 ({days_held}거래일)"

                    # 6. 하드 리미트 — disclosure 유무와 무관하게 max_hold_days 초과 시 강제 청산
                    if not sell_reason and days_held >= max_hold_days:
                        sell_reason = f"최대 보유일 초과 ({days_held}거래일)"

                if sell_reason:
                    if sell_qty_override is not None:
                        sell_qty = sell_qty_override  # 분할익절: 원수량 기준 매도량
                    else:
                        sell_qty = max(1, int(h.quantity * sell_ratio))
                    trade = await self._execute_sell(
                        h.stock_code,
                        sell_qty,
                        0,
                        estimated_price=current_price,
                        stock_name=h.stock_name,
                        trade_reason=sell_reason[:64],
                    )
                    if trade.status in SELL_SUCCESS_STATUSES:
                        self._mark_sell_pending(h.stock_code)
                        if self._capital_manager:
                            await self._capital_manager.release(self._strategy_type, trade.price * trade.quantity)
                        if self._risk_manager:
                            profit = calculate_net_profit(
                                float(h.average_buy_price),
                                float(trade.price),
                                trade.quantity,
                            )
                            total_asset = await self._portfolio.get_total_asset()
                            self._risk_manager.record_trade(h.stock_code, trade.total_amount, profit, total_asset)
                        if new_partial_done is not None:
                            # 분할익절 성공 → 완료 레벨 수 갱신
                            self._partial_levels_done[h.stock_code] = new_partial_done
                        elif sell_ratio >= 1.0:
                            # 전량 청산 → 분할 상태 제거
                            self._partial_levels_done.pop(h.stock_code, None)
                        logger.info(
                            "스윙 청산",
                            strategy=self._strategy_type,
                            stock_code=h.stock_code,
                            reason=sell_reason,
                            days=days_held,
                            pnl=f"{pnl_pct:.1%}",
                        )

                        pnl_sign = "+" if pnl_pct >= 0 else ""
                        await send_telegram(
                            f"[스윙 매도] {h.stock_code}\n"
                            f"  수량: {sell_qty:,}주 | 가격: {current_price:,}원\n"
                            f"  수익률: {pnl_sign}{pnl_pct:.2%} | 보유: {days_held}거래일\n"
                            f"  사유: {sell_reason}"
                        )
            except Exception as e:
                logger.error(
                    "스윙 청산 체크 실패",
                    strategy=self._strategy_type,
                    stock_code=h.stock_code,
                    error=str(e),
                )

    async def _check_emergency_stop(self) -> None:
        """장 시작 직후 긴급 손절 전용 체크 (손절 조건만 확인)"""
        await self._check_exits(emergency_stop_only=True)
