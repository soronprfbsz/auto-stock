"""종가 눌림목 반등 엔진

14:30 스캔 → 15:20 종가 매수 → 익일 분할 익절/손절
"""

import asyncio
from datetime import datetime

import redis.asyncio as aioredis
import structlog
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.market.calendar import is_kr_business_day
from app.common.market.timezone import KST
from app.common.notification.telegram import send_telegram
from app.common.stock.resolver import resolve_stock_name
from app.domains.disclosure.models import Disclosure
from app.domains.disclosure.scan_registration import register_scan_candidate_disclosures
from app.domains.setting.repositories import SettingRepository
from app.worker.trading.core.defaults import BUY_SUCCESS_STATUSES, DEFAULT_INITIAL_CAPITAL, SELL_SUCCESS_STATUSES
from app.worker.trading.core.engine_base import EngineBase
from app.worker.trading.executor.risk_manager import RiskManager, calculate_net_profit
from app.worker.trading.exit import resolve_exit_config
from app.worker.trading.strategy.pullback.scanner import PullbackScanner

logger = structlog.get_logger()


def _build_candidate_context(
    *,
    candidate,
    session,
    captured_at: datetime,
    trading_minute_kst: str,
    captured_phase: str,
    ai_assessment=None,
):
    """build_entry_context 래퍼 — pullback 전용.

    PullbackCandidate(스캐너 산출)는 정상 분기, RestoredCandidate처럼 score 구성요소 원본
    입력이 없는 경량 객체는 score_components에 ``_restored=True`` 마커만 둔다.
    """
    from app.worker.trading.strategy._shared.entry_context import (
        build_entry_context,
        serialize_ai_assessment,
    )
    from app.worker.trading.strategy.pullback.scanner import PullbackCandidate

    if isinstance(candidate, PullbackCandidate):
        return build_entry_context(
            strategy_type="pullback",
            candidate=candidate,
            session=session,
            captured_phase=captured_phase,
            captured_at=captured_at,
            trading_minute_kst=trading_minute_kst,
            ai_assessment=ai_assessment,
        )

    return {
        "captured_at": captured_at.isoformat(),
        "captured_phase": captured_phase,
        "session": {
            "kospi_change_pct": session.kospi_change_pct,
            "kosdaq_change_pct": session.kosdaq_change_pct,
            "trading_minute_kst": trading_minute_kst,
        },
        "score_components": {
            "total_score": float(getattr(candidate, "score", 0.0) or 0.0),
            "_restored": True,
        },
        "ai": serialize_ai_assessment(ai_assessment),
        "shadow": None,
    }


_DEFAULTS = {
    # 기본값 = 운영 튜닝값(seeds.py와 동기화). config 미지정 시 폴백.
    "stop_loss_pct": -0.045,  # R:R 흡수 위해 -0.04 → -0.045
    "take_profit_pct": 0.05,
    # 분할익절 단계 (pct, sell_ratio). 마지막 단계는 sell_ratio 무시하고 잔여 전량.
    # 화면 표시(exit_rules.partial_take_profit.levels)와 sell_ratio가 일치하도록 통합.
    "partial_exit_levels": [(0.02, 0.33), (0.04, 0.33), (0.05, 1.0)],
    # 눌림 반등은 11:00 전후까지 추가 모멘텀 기회 흔함 (10:30 → 11:00).
    "morning_exit_hour": 11,
    "morning_exit_minute": 0,
    "max_holdings": 5,
}


def compute_partial_exit_plan(
    *,
    quantity: int,
    pnl_pct: float,
    levels: list[tuple[float, float]],
    done_level: int,
) -> tuple[int, int, int]:
    """현재 pnl이 도달한 최고 단계까지 한 번에 매도하는 계획을 반환한다.

    시초가 갭 등으로 한 호출에 여러 단계를 동시 충족하면 누적 sell_ratio로 한 번에 매도.
    마지막 단계 도달 시 sell_ratio 무시하고 잔여 전량 매도.

    Returns:
        (sell_qty, last_reached_index, next_done_level)
        - sell_qty=0 이면 매도 없음 (어느 단계도 도달 못 함)
        - last_reached_index: 마지막으로 도달한 단계 인덱스 (sell 발생 시에만 의미)
        - next_done_level: 처리 완료 후 갱신할 done_level 값
    """
    max_reached = done_level - 1
    for i in range(done_level, len(levels)):
        if pnl_pct >= levels[i][0]:
            max_reached = i
        else:
            break
    if max_reached < done_level:
        return 0, done_level, done_level

    is_last = max_reached == len(levels) - 1
    if is_last:
        sell_qty = quantity
    else:
        cumulative_ratio = sum(levels[i][1] for i in range(done_level, max_reached + 1))
        sell_qty = max(1, min(quantity, int(quantity * cumulative_ratio)))
    return sell_qty, max_reached, max_reached + 1


class PullbackEngine(EngineBase):
    """종가 눌림목 반등 엔진"""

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
            default_strategy_type="pullback",
        )
        self._risk_manager: RiskManager | None = None
        self._index_session_provider = None  # type: ignore[assignment]
        self._ai_assessments_by_code: dict = {}

        self._cfg = dict(_DEFAULTS)
        self._scan_done_today: str = ""
        self._entry_done_today: str = ""
        self._non_business_day_logged: str = ""
        self._candidates: list = []

        # 분할 익절 상태: stock_code → 완료된 익절 레벨 인덱스
        self._partial_exit_done: dict[str, int] = {}
        self._scan_log_id: str | None = None

        # position_sizing 기본값 (_load_config에서 덮어씀)
        self._parse_common_position_sizing(
            None,
            default_min=0.20,
            default_base=0.30,
            default_max=0.45,
            default_tier_max=80,
            default_tier_base=50,
        )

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
            if ec.partial_take_profit.is_enabled and ec.partial_take_profit.levels:
                self._cfg["partial_exit_levels"] = [(lv.pct, lv.sell_ratio) for lv in ec.partial_take_profit.levels]
            if ec.force_exit.is_enabled:
                self._cfg["morning_exit_hour"] = ec.force_exit.hour
                self._cfg["morning_exit_minute"] = ec.force_exit.minute

        risk_config = config.get("risk", {}) if config else {}
        self._risk_manager = RiskManager(risk_config)

        # position_sizing 설정 로드 (없으면 기본값 유지)
        if (config or {}).get("position_sizing"):
            self._parse_common_position_sizing(
                config,
                default_min=self._ps_min_ratio,
                default_base=self._ps_base_ratio,
                default_max=self._ps_max_ratio,
                default_tier_max=self._ps_tier_max_threshold,
                default_tier_base=self._ps_tier_base_threshold,
            )
        logger.info("눌림목 반등 설정 로드", config=self._cfg, strategy=self._strategy_type)

    async def start(self) -> None:
        self._is_running = True
        await self._init_kis()
        await self._load_config()

        logger.info("엔진 시작", strategy_type=self._strategy_type, label="눌림목반등")

        while self._is_running:
            try:
                now = datetime.now(KST)
                today = now.strftime("%Y-%m-%d")
                hour, minute = now.hour, now.minute

                if not is_kr_business_day(now):
                    if self._non_business_day_logged != today:
                        logger.info("비영업일로 눌림목 엔진 대기", date=today, strategy=self._strategy_type)
                        self._non_business_day_logged = today
                    await asyncio.sleep(300)
                    continue

                # 14:30~14:40 — 종목 스캔 + AI 필터
                if hour == 14 and 30 <= minute < 40 and self._scan_done_today != today:
                    await self._scan_candidates()
                    self._scan_done_today = today
                    continue

                # 15:20~15:30 — 종가 매수.
                # 매분 재시도: while 루프 끝의 sleep(60)을 거쳐 1분 간격으로 다시 진입.
                # `continue` 를 쓰면 sleep 을 건너뛰어 폭주가 발생하므로 사용 금지.
                # 매수 루프는 disclosure.entered_at 마킹 + already_holding/사전 예약 거절 가드로
                # idempotent하므로, 일시적 실패 종목만 다음 분에서 재시도된다.
                if hour == 15 and 20 <= minute < 30:
                    await self._closing_price_entry()
                    self._entry_done_today = today

                # 09:00 ~ 14:30 — 미청산 보유 종목 매도. 매 cycle 시도.
                # _morning_exit 는 sell_pending guard + 손익절/시간만료 평가가 있어
                # 보유 0이면 즉시 return, 매 분 호출 안전. 14:30(scan 직전)까지
                # catchup 윈도우를 두어 trading-engine 재기동 등으로 윈도우를 놓쳐도
                # 그날 청산이 영구 누락되지 않도록 한다.
                t = hour * 60 + minute
                if 9 * 60 <= t < 14 * 60 + 30:
                    await self._morning_exit()

                # 활성 시간대 외 → 다음 활성 시간까지 sleep
                # 활성: 09:00~14:30 (매도/catchup), 14:30~14:40 (스캔), 15:20~15:30 (매수)
                if t >= 15 * 60 + 30:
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
                logger.error("눌림목 엔진 오류", error=str(e), strategy=self._strategy_type)
                await asyncio.sleep(60)

    # ── 스캔 ─────────────────────────────────────────────

    async def _scan_candidates(self) -> None:
        """14:30 종목 스캔 — AI 필터 포함"""
        from app.common.logging.scan_logger import record_scan

        strategy_config_id = await SettingRepository(self._db).find_config_id_by_strategy_type(self._strategy_type)

        logger.info("눌림목 반등 스캔 시작", strategy=self._strategy_type)
        kis_stock = await self._get_kis_stock()

        from datetime import timezone

        from app.common.market.index_session import IndexSession, IndexSessionProvider

        if self._index_session_provider is None:
            self._index_session_provider = IndexSessionProvider(kis_stock)
        try:
            session = await self._index_session_provider.fetch()
            captured_at = datetime.now(timezone.utc)
            trading_minute_kst = datetime.now(KST).strftime("%H:%M")
        except Exception as e:
            logger.warning(
                "context 컨텍스트 준비 실패 — context는 부분/null로 기록됨",
                error=str(e),
                strategy=self._strategy_type,
            )
            session = IndexSession(kospi_change_pct=None, kosdaq_change_pct=None)
            captured_at = datetime.now(timezone.utc)
            trading_minute_kst = datetime.now(KST).strftime("%H:%M")

        scanner_cfg = (self._injected_config or {}).get("scanner", {})
        scanner = PullbackScanner(scanner_cfg)
        raw_candidates, diagnostics = await scanner.scan_with_diagnostics(kis_stock)

        # AI 필터: 눌림의 질 + 반등 확률 평가 — 병렬 처리
        from app.common.logging.ai_decision_logger import save_ai_decision
        from app.worker.trading.ai_advisor.config import create_ai_advisor

        sem = asyncio.Semaphore(5)
        targets = raw_candidates[:10]

        async def _assess(c):
            async with sem:
                advisor = create_ai_advisor(strategy_type=self._strategy_type)
                return await advisor.safe_assess_pullback(c.stock_code, c.stock_name, c.detail)

        assessments = await asyncio.gather(*[_assess(c) for c in targets], return_exceptions=True)

        filtered = []
        ai_results: dict[str, str] = {}  # stock_code → 'buy' | 'skip' | 'error'
        self._ai_assessments_by_code = {}
        for c, result in zip(targets, assessments):
            if isinstance(result, BaseException):
                logger.warning(
                    "눌림목 AI 평가 실패",
                    stock_code=c.stock_code,
                    error=str(result),
                    strategy=self._strategy_type,
                )
                ai_results[c.stock_code] = "error"
                filtered.append(c)
                continue
            assessment = result
            self._ai_assessments_by_code[c.stock_code] = assessment
            decision = "hold" if assessment.verdict == "skip" else "buy"
            await save_ai_decision(
                self._db,
                stock_code=c.stock_code,
                decision=decision,
                confidence=assessment.bounce_score / 100,
                reasoning=assessment.reason,
                strategy_type=self._strategy_type,
                trading_mode=self._trading_mode,
                indicators={"scan_detail": c.detail},
                provider="gemini",
                model="gemini-2.5-flash",
            )
            if assessment.verdict == "skip":
                logger.info(
                    "눌림목 AI 차단",
                    stock_code=c.stock_code,
                    reason=assessment.reason,
                    strategy=self._strategy_type,
                )
                ai_results[c.stock_code] = "skip"
                continue
            c.score += assessment.bounce_score * 0.3
            c.detail += f" | AI반등={assessment.bounce_score}점({assessment.reason[:40]})"
            ai_results[c.stock_code] = "buy"
            filtered.append(c)

        self._candidates = filtered[: self._cfg["max_holdings"]]

        # 장중 반복 스캔으로 같은 종목이 재선정돼도 헬퍼가 unique(rcept_no, trading_mode) 충돌을 skip 처리.
        await register_scan_candidate_disclosures(
            self._db,
            prefix="pullback",
            tag="[눌림목반등]",
            candidates=self._candidates,
            trading_mode=self._trading_mode,
            strategy_config_id=strategy_config_id,
        )
        await self._db.commit()

        if not raw_candidates:
            logger.info("눌림목 반등: 조건 충족 종목 없음", strategy=self._strategy_type)

        logger.info("눌림목 반등 스캔 완료", candidates=len(self._candidates), strategy=self._strategy_type)
        status = "no_data" if not raw_candidates else "success"
        base_message = f"{diagnostics.total_checked}종목 스캔 → {len(self._candidates)}건 후보"
        scan_log = await record_scan(
            self._db,
            self._strategy_type,
            total_checked=diagnostics.total_checked,
            candidates_found=len(raw_candidates),
            candidates_passed=len(self._candidates),
            filter_passed=len(self._candidates),
            status=status,
            message=base_message,
            strategy_config_id=strategy_config_id,
            trading_mode=self._trading_mode,
        )
        if scan_log is None:
            return  # 기록 실패 — scan_detail 도 스킵하고 다음 사이클로
        self._pipeline_ids: dict[str, str] = {}
        self._scan_log_id = scan_log.id

        from uuid import uuid4

        from app.common.logging.scan_detail_logger import record_scan_detail

        # ── candidate phase 기록 (품질 필터 통과 = 후보 선정) ──
        candidate_pipe_ids: dict[str, str] = {}
        for c in raw_candidates:
            pipe_id = str(uuid4())
            candidate_pipe_ids[c.stock_code] = pipe_id
            await record_scan_detail(
                self._db,
                scan_log_id=scan_log.id,
                stock_code=c.stock_code,
                stock_name=c.stock_name,
                phase="candidate",
                score=c.score,
                detail=c.detail[:200],
                trading_mode=self._trading_mode,
                strategy_type=self._strategy_type,
                pipeline_id=pipe_id,
                context=_build_candidate_context(
                    candidate=c,
                    session=session,
                    captured_at=captured_at,
                    trading_minute_kst=trading_minute_kst,
                    captured_phase="candidate",
                    ai_assessment=None,
                ),
            )

        final_codes = {c.stock_code for c in self._candidates}
        filtered_codes = {c.stock_code for c in filtered}
        for c in raw_candidates:
            pipe_id = candidate_pipe_ids.get(c.stock_code, str(uuid4()))
            verdict = ai_results.get(c.stock_code)
            if verdict == "skip":
                phase = "ai_block"
            elif verdict in ("buy", "error"):
                phase = "ai_pass"
            else:
                phase = "score_pass"
            if phase == "ai_pass":
                self._pipeline_ids[c.stock_code] = pipe_id
            await record_scan_detail(
                self._db,
                scan_log_id=scan_log.id,
                stock_code=c.stock_code,
                stock_name=c.stock_name,
                phase=phase,
                score=c.score,
                detail=c.detail[:200],
                trading_mode=self._trading_mode,
                strategy_type=self._strategy_type,
                pipeline_id=pipe_id,
                context=_build_candidate_context(
                    candidate=c,
                    session=session,
                    captured_at=captured_at,
                    trading_minute_kst=trading_minute_kst,
                    captured_phase=phase,
                    ai_assessment=self._ai_assessments_by_code.get(c.stock_code),
                ),
            )
            # AI 통과했지만 max_holdings cap으로 탈락 → 후속 기록
            if c.stock_code in filtered_codes and c.stock_code not in final_codes:
                await record_scan_detail(
                    self._db,
                    scan_log_id=scan_log.id,
                    stock_code=c.stock_code,
                    stock_name=c.stock_name,
                    phase="max_holdings_block",
                    block_reason=f"max_holdings={self._cfg['max_holdings']} cap 도달",
                    detail=c.detail[:200],
                    trading_mode=self._trading_mode,
                    strategy_type=self._strategy_type,
                    pipeline_id=pipe_id,
                    context=_build_candidate_context(
                        candidate=c,
                        session=session,
                        captured_at=captured_at,
                        trading_minute_kst=trading_minute_kst,
                        captured_phase="max_holdings_block",
                        ai_assessment=self._ai_assessments_by_code.get(c.stock_code),
                    ),
                )
        for r in diagnostics.rejected:
            await record_scan_detail(
                self._db,
                scan_log_id=scan_log.id,
                stock_code=r.stock_code,
                stock_name=r.stock_name,
                phase="quality_block",
                block_reason=r.reason,
                detail=(r.detail or r.reason)[:200],
                price_at_event=r.current_price,
                trading_mode=self._trading_mode,
                strategy_type=self._strategy_type,
                pipeline_id=str(uuid4()),
            )
        await self._db.commit()

    # ── 매수 ─────────────────────────────────────────────

    async def _record_entry_detail(
        self,
        candidate,
        phase: str,
        *,
        block_reason: str | None = None,
        price_at_event: int | None = None,
        detail: str | None = None,
        context: dict | None = None,
    ) -> None:
        """후보가 매수 단계에서 어디까지 진행됐는지 기록한다.

        스캔(14:30~14:40)과 매수(15:20~15:30) 사이의 1시간 가까운 텀 동안
        trading-engine 재시작이 한 번이라도 일어나면 self._scan_log_id 가
        None 으로 reset 되어 매수 단계 phase 기록이 모두 누락된다. 이를
        막기 위해 closing_price/breakout/swing 과 동일하게 공용 헬퍼
        record_entry_detail 을 사용한다 — DB 에서 최근 ai_pass 파이프라인을
        조회해 자동 매칭하므로 인스턴스 상태에 무관하다.
        """
        from app.common.logging.scan_detail_logger import record_entry_detail

        await record_entry_detail(
            self._db,
            stock_code=candidate.stock_code,
            stock_name=candidate.stock_name,
            strategy_type=self._strategy_type,
            phase=phase,
            trading_mode=self._trading_mode,
            block_reason=block_reason,
            detail=(detail or candidate.detail)[:200],
            price_at_event=price_at_event,
            score=candidate.score,
            context=context,
        )

    async def _closing_price_entry(self) -> None:
        """15:20~15:30 종가 매수"""
        # 레짐 게이트: 전일 미국장(SPX) 하락 시 진입 보류(config.scanner 로 제어, 기본 OFF).
        from app.common.market.regime import us_regime_blocks_entry

        _scanner_cfg = (self._injected_config or {}).get("scanner", {})
        _blocked, _us_ret = await us_regime_blocks_entry(self._db, _scanner_cfg)
        if _blocked:
            logger.info(
                "레짐 게이트: 전일 미국장 하락 — 진입 보류",
                strategy=self._strategy_type,
                prior_us_return=round(_us_ret, 4) if _us_ret is not None else None,
            )
            # 관측성(ADR 0005 후속): 배치 전체가 막혀도 후보별 차단 사유를 남긴다.
            # 기록이 없으면 UI에서 "대표선정됐는데 미매수"가 이유 없이 증발한 것처럼 보인다.
            _th = float(_scanner_cfg.get("regime_us_threshold", 0.0))
            _us_pct = round(_us_ret * 100, 3) if _us_ret is not None else None
            _reason = f"regime_us_block(전일 SPX {_us_pct}% < 문턱 {round(_th * 100, 3)}%)"
            for c in await self._restore_candidates_from_db():
                await self._record_entry_detail(c, "entry_rejected", block_reason=_reason)
            return

        from datetime import timezone

        from app.common.market.index_session import IndexSession, IndexSessionProvider

        # session/시각 재계산 — IndexSessionProvider 5분 캐시 덕분에 _scan_candidates 직후라면 재호출 비용 없음
        _kis_stock_for_session = await self._get_kis_stock()
        if self._index_session_provider is None:
            self._index_session_provider = IndexSessionProvider(_kis_stock_for_session)
        try:
            session = await self._index_session_provider.fetch()
            captured_at = datetime.now(timezone.utc)
            trading_minute_kst = datetime.now(KST).strftime("%H:%M")
        except Exception as e:
            logger.warning(
                "context 컨텍스트 준비 실패 — context는 부분/null로 기록됨",
                error=str(e),
                strategy=self._strategy_type,
            )
            session = IndexSession(kospi_change_pct=None, kosdaq_change_pct=None)
            captured_at = datetime.now(timezone.utc)
            trading_minute_kst = datetime.now(KST).strftime("%H:%M")

        # 항상 DB에서 대표 후보만 재조회 (대표 선정 배치 이후 상태 반영)
        self._candidates = await self._restore_candidates_from_db()

        if not self._ai_assessments_by_code:
            logger.warning(
                "entry-phase: AI assessments cache empty (likely restart) — context.ai will be null",
                strategy=self._strategy_type,
            )

        if not self._candidates:
            logger.info("눌림목 반등: 매수 후보 없음", strategy=self._strategy_type)
            return

        max_holdings = self._cfg["max_holdings"]
        kis_stock = await self._get_kis_stock()

        # 방안 A: 점수 비례 정규화로 전략자본 100% 배분
        batch_allocations: dict[str, int] = {}
        if self._capital_manager:
            weights: list[tuple[str, float]] = []
            for c in self._candidates:
                score = c.score or 0
                if score >= self._ps_tier_max_threshold:
                    w = self._ps_max_ratio
                elif score >= self._ps_tier_base_threshold:
                    w = self._ps_base_ratio
                else:
                    w = self._ps_min_ratio
                weights.append((c.stock_code, w))
            batch_allocations = await self._capital_manager.allocate_batch(self._strategy_type, weights)

        for c in self._candidates:
            # 매번 재조회: KIS sync 등 외부 갱신과의 격차 해소
            current_holdings = await self._portfolio.get_holdings_count()
            if current_holdings >= max_holdings:
                await self._record_entry_detail(
                    c,
                    "max_holdings_block",
                    block_reason=f"최대 보유 종목 수 제한({max_holdings}개) 도달",
                    context=_build_candidate_context(
                        candidate=c,
                        session=session,
                        captured_at=captured_at,
                        trading_minute_kst=trading_minute_kst,
                        captured_phase="max_holdings_block",
                        ai_assessment=self._ai_assessments_by_code.get(c.stock_code),
                    ),
                )
                break

            existing = await self._portfolio.get_holding(c.stock_code)
            if existing:
                await self._record_entry_detail(
                    c,
                    "already_holding",
                    block_reason="이미 보유 중",
                    context=_build_candidate_context(
                        candidate=c,
                        session=session,
                        captured_at=captured_at,
                        trading_minute_kst=trading_minute_kst,
                        captured_phase="already_holding",
                        ai_assessment=self._ai_assessments_by_code.get(c.stock_code),
                    ),
                )
                continue

            try:
                price_data = await kis_stock.get_price(c.stock_code)
                current_price = price_data.current_price
                if current_price <= 0:
                    await self._record_entry_detail(
                        c,
                        "price_block",
                        block_reason="현재가 조회 실패",
                        context=_build_candidate_context(
                            candidate=c,
                            session=session,
                            captured_at=captured_at,
                            trading_minute_kst=trading_minute_kst,
                            captured_phase="price_block",
                            ai_assessment=self._ai_assessments_by_code.get(c.stock_code),
                        ),
                    )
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
                    allocated = batch_allocations.get(c.stock_code, 0)
                    quantity = allocated // current_price if current_price > 0 else 0
                    if quantity == 0:
                        logger.info(
                            "가용자금 부족",
                            stock_code=c.stock_code,
                            allocated=allocated,
                            price=current_price,
                            strategy=self._strategy_type,
                        )
                        await self._record_entry_detail(
                            c,
                            "capital_block",
                            block_reason=f"배분액={allocated:,}<price={current_price:,}",
                            price_at_event=current_price,
                            context=_build_candidate_context(
                                candidate=c,
                                session=session,
                                captured_at=captured_at,
                                trading_minute_kst=trading_minute_kst,
                                captured_phase="capital_block",
                                ai_assessment=self._ai_assessments_by_code.get(c.stock_code),
                            ),
                        )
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
                            "눌림목 리스크 거부",
                            stock_code=c.stock_code,
                            reason=reason,
                            strategy=self._strategy_type,
                        )
                        await self._record_entry_detail(
                            c,
                            "risk_block",
                            block_reason=reason,
                            price_at_event=current_price,
                            context=_build_candidate_context(
                                candidate=c,
                                session=session,
                                captured_at=captured_at,
                                trading_minute_kst=trading_minute_kst,
                                captured_phase="risk_block",
                                ai_assessment=self._ai_assessments_by_code.get(c.stock_code),
                            ),
                        )
                        continue

                stock_name = await resolve_stock_name(self._db, c.stock_code, kis_stock)
                buy_reason = f"눌림목 (score:{c.score:.0f})"[:64]

                # 사전 예약: 다른 전략의 동시 매수와의 race 차단
                reserve_amount = quantity * current_price
                reserved_ok = True
                if self._capital_manager and reserve_amount > 0:
                    reserved_ok = await self._capital_manager.try_reserve(self._strategy_type, reserve_amount)
                if not reserved_ok:
                    logger.info(
                        "사전 예약 실패 — 잔여 배분 부족",
                        stock_code=c.stock_code,
                        reserve_amount=reserve_amount,
                        strategy=self._strategy_type,
                    )
                    await self._record_entry_detail(
                        c,
                        "capital_block",
                        block_reason=f"사전 예약 거절(reserve={reserve_amount:,})",
                        price_at_event=current_price,
                        context=_build_candidate_context(
                            candidate=c,
                            session=session,
                            captured_at=captured_at,
                            trading_minute_kst=trading_minute_kst,
                            captured_phase="capital_block",
                            ai_assessment=self._ai_assessments_by_code.get(c.stock_code),
                        ),
                    )
                    continue

                # 동시호가(15:20-15:30) 종가 일괄 매칭은 지정가가 종가와 정확히 일치해야만
                # 체결된다. 시장가(price=0)로 발주해 종가에 무조건 매칭되도록 한다 —
                # 이 함수는 15:20-15:30 윈도우에서만 호출됨 (engine.py:237).
                trade = await self._execute_buy(
                    c.stock_code,
                    quantity,
                    0,
                    estimated_price=current_price,
                    stock_name=stock_name,
                    trade_reason=buy_reason,
                )
                if trade.status in BUY_SUCCESS_STATUSES:
                    await self._portfolio.update_after_buy(
                        c.stock_code,
                        stock_name,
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
                    # disclosure.entered_at 마킹 — 다음 iteration의 _restore_candidates_from_db에서
                    # entered_at IS NULL 조건으로 제외되어야 같은 종목 반복 매수 폭주를 방지한다.
                    today_str = datetime.now(KST).strftime("%Y%m%d")
                    await self._db.execute(
                        update(Disclosure)
                        .where(
                            Disclosure.stock_code == c.stock_code,
                            Disclosure.rcept_no.like(f"pullback_%_{today_str}"),
                            Disclosure.trading_mode == self._trading_mode,
                            Disclosure.entered_at.is_(None),
                        )
                        .values(
                            entered_at=datetime.now(timezone.utc),
                            entered_price=trade.price,
                        )
                    )
                    await self._db.commit()
                    self._partial_exit_done[c.stock_code] = 0
                    if self._risk_manager:
                        self._risk_manager.record_trade(
                            c.stock_code,
                            trade.total_amount,
                            total_asset=risk_total_asset,
                        )
                    # current_holdings 는 다음 iteration 시작 시 재조회 — 로컬 +1 불필요
                    logger.info(
                        "눌림목 매수",
                        stock_code=c.stock_code,
                        stock_name=stock_name,
                        price=current_price,
                        quantity=quantity,
                        strategy=self._strategy_type,
                    )
                    await send_telegram(
                        f"[Dante(눌림목반등) 매수] {stock_name}({c.stock_code})\n"
                        f"  수량: {trade.quantity:,}주 | 가격: {trade.price:,}원\n"
                        f"  금액: {trade.price * trade.quantity:,}원 | 점수: {c.score:.0f}"
                    )
                    await self._record_entry_detail(
                        c,
                        "entry",
                        price_at_event=trade.price,
                        detail=f"매수 완료 quantity={trade.quantity} price={trade.price}",
                        context=_build_candidate_context(
                            candidate=c,
                            session=session,
                            captured_at=captured_at,
                            trading_minute_kst=trading_minute_kst,
                            captured_phase="entry",
                            ai_assessment=self._ai_assessments_by_code.get(c.stock_code),
                        ),
                    )
                else:
                    # 매수 실패 → 사전 예약 롤백
                    if self._capital_manager and reserve_amount > 0:
                        await self._capital_manager.release(self._strategy_type, reserve_amount)
                    await self._record_entry_detail(
                        c,
                        "order_failed",
                        block_reason=trade.error_message or trade.status,
                        price_at_event=current_price,
                        context=_build_candidate_context(
                            candidate=c,
                            session=session,
                            captured_at=captured_at,
                            trading_minute_kst=trading_minute_kst,
                            captured_phase="order_failed",
                            ai_assessment=self._ai_assessments_by_code.get(c.stock_code),
                        ),
                    )
            except Exception as e:
                # 예외 → 사전 예약이 있었다면 롤백
                if self._capital_manager and "reserve_amount" in locals() and reserve_amount > 0 and reserved_ok:
                    try:
                        await self._capital_manager.release(self._strategy_type, reserve_amount)
                    except Exception:
                        pass
                logger.error(
                    "눌림목 매수 실패",
                    stock_code=c.stock_code,
                    error=str(e),
                    strategy=self._strategy_type,
                )
                await self._record_entry_detail(
                    c,
                    "order_failed",
                    block_reason=str(e),
                    context=_build_candidate_context(
                        candidate=c,
                        session=session,
                        captured_at=captured_at,
                        trading_minute_kst=trading_minute_kst,
                        captured_phase="order_failed",
                        ai_assessment=self._ai_assessments_by_code.get(c.stock_code),
                    ),
                )

    # ── 매도 (분할 익절) ─────────────────────────────────

    async def _morning_exit(self) -> None:
        """익일 오전 매도 — 손절/분할 익절/시간 만료"""
        holdings = await self._portfolio.get_holdings()
        if not holdings:
            return

        kis_stock = await self._get_kis_stock()
        now = datetime.now(KST)
        exit_hour = self._cfg["morning_exit_hour"]
        exit_min = self._cfg["morning_exit_minute"]
        force_exit = now.hour > exit_hour or (now.hour == exit_hour and now.minute >= exit_min)

        levels = self._cfg["partial_exit_levels"]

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

                # 손절 체크 (전량) — 강제청산이므로 시장가
                if pnl_pct <= self._cfg["stop_loss_pct"]:
                    await self._sell_all(h, current_price, kis_stock, f"손절 {pnl_pct:.1%}", market=True)
                    continue

                # 분할 익절 체크 — 옵션 B 누적 매도:
                # 한 호출에서 done_level부터 pnl이 도달한 최고 단계까지 한 번에 처리.
                # 시초가 갭 등으로 마지막 단계까지 도달 시 sell_ratio 무시하고 잔여 전량.
                done_level = self._partial_exit_done.get(h.stock_code, 0)
                sell_qty, last_reached, next_done = compute_partial_exit_plan(
                    quantity=h.quantity,
                    pnl_pct=pnl_pct,
                    levels=levels,
                    done_level=done_level,
                )
                if sell_qty > 0:
                    total_parts = len(levels)
                    last_pct_pct = levels[last_reached][0] * 100
                    step_label = (
                        f"{done_level + 1}/{total_parts}"
                        if last_reached == done_level
                        else f"{done_level + 1}~{last_reached + 1}/{total_parts}"
                    )
                    stock_name = await resolve_stock_name(self._db, h.stock_code, kis_stock)
                    logger.info(
                        "눌림목 분할 익절",
                        stock_code=h.stock_code,
                        level=f"+{last_pct_pct:.0f}%",
                        step=step_label,
                        quantity=sell_qty,
                        pnl=f"{pnl_pct:.1%}",
                        strategy=self._strategy_type,
                    )
                    sell_reason = f"분할익절 +{last_pct_pct:.0f}% ({step_label})"[:64]
                    trade = await self._execute_sell(
                        h.stock_code,
                        sell_qty,
                        current_price,
                        stock_name=stock_name,
                        trade_reason=sell_reason,
                    )
                    if trade.status in SELL_SUCCESS_STATUSES:
                        self._mark_sell_pending(h.stock_code)
                        if self._capital_manager:
                            await self._capital_manager.release(self._strategy_type, trade.price * trade.quantity)
                        profit = calculate_net_profit(buy_price, float(trade.price), trade.quantity)
                        total_asset = await self._portfolio.get_total_asset()
                        if self._risk_manager:
                            self._risk_manager.record_trade(
                                h.stock_code,
                                trade.total_amount,
                                profit,
                                total_asset,
                            )
                        self._partial_exit_done[h.stock_code] = next_done
                    continue

                # 시간 만료: 잔여 전량 청산 — 강제청산이므로 시장가
                if force_exit:
                    await self._sell_all(
                        h,
                        current_price,
                        kis_stock,
                        f"시간만료 {exit_hour}:{exit_min:02d} pnl={pnl_pct:.1%}",
                        market=True,
                    )
            except Exception as e:
                logger.error(
                    "눌림목 매도 실패",
                    stock_code=h.stock_code,
                    error=str(e),
                    strategy=self._strategy_type,
                )

    async def _sell_all(self, holding, current_price: int, kis_stock, reason: str, *, market: bool = False) -> None:
        """전량 매도 헬퍼.

        market=True(손절·시간만료 등 강제청산)는 시장가(price=0 → KIS ORD_DVSN=01)로 내
        체결을 보장한다. limit(현재가)은 가격이 그 아래로 빠지면 미체결로 포지션이 이월되는
        문제가 있었다(2026-06-18 한화생명). 추정가(estimated_price)는 기록·P&L용 현재가.
        """
        stock_name = await resolve_stock_name(self._db, holding.stock_code, kis_stock)
        logger.info("눌림목 매도", stock_code=holding.stock_code, reason=reason, strategy=self._strategy_type)
        trade = await self._execute_sell(
            holding.stock_code,
            holding.quantity,
            0 if market else current_price,
            estimated_price=current_price,
            stock_name=stock_name,
            trade_reason=reason[:64],
        )
        if trade.status in SELL_SUCCESS_STATUSES:
            buy_price = float(holding.average_buy_price)
            self._mark_sell_pending(holding.stock_code)
            if self._capital_manager:
                await self._capital_manager.release(self._strategy_type, trade.price * trade.quantity)
            profit = calculate_net_profit(buy_price, float(trade.price), trade.quantity)
            total_asset = await self._portfolio.get_total_asset()
            if self._risk_manager:
                self._risk_manager.record_trade(
                    holding.stock_code,
                    trade.total_amount,
                    profit,
                    total_asset,
                )
            self._partial_exit_done.pop(holding.stock_code, None)

    async def _restore_candidates_from_db(self) -> list:
        """재기동 시 DB(Disclosure)에서 당일 미진입 후보를 복구"""
        from dataclasses import dataclass

        from sqlalchemy import select

        today_str = datetime.now(KST).strftime("%Y%m%d")

        result = await self._db.execute(
            select(Disclosure)
            .where(
                Disclosure.rcept_no.like(f"pullback_%_{today_str}"),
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
        logger.info("눌림목반등 DB에서 당일 후보 복구", count=len(candidates), strategy=self._strategy_type)
        return candidates
