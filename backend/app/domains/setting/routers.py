import json
import uuid

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dependency import get_db, get_redis
from app.common.exceptions import NotFoundError, ValidationError
from app.common.schema import ListResponse
from app.common.seeds import reset_to_defaults
from app.domains.disclosure.score_utils import clamp_score_100
from app.domains.setting.schemas import (
    EngineParamsResponse,
    ScanCandidateResponse,
    ScanResponse,
    ScanTaskCreatedResponse,
    ScanTaskResponse,
    StrategyConfigCreateRequest,
    StrategyConfigResponse,
    StrategyConfigUpdateRequest,
)
from app.domains.setting.services import SettingService
from app.worker.trading.core.constants import (
    AI_BLOCK_MIN_CONFIDENCE,
    EVAL_COOLDOWN_SEC,
    MARKET_CLOSE_EXIT_HOUR,
    MARKET_CLOSE_EXIT_MIN,
    MARKET_OPEN_BUFFER_MIN,
)
from app.worker.trading.executor.risk_manager import (
    COMMISSION_RATE,
    TAX_RATE,
)
from app.worker.trading.jobs.scan_worker import (
    SCAN_REQUEST_CHANNEL,
    SCAN_TASK_KEY_PREFIX,
    SCAN_TASK_TTL,
)

router = APIRouter()


@router.get("/strategy-configs", response_model=ListResponse[StrategyConfigResponse])
async def get_strategy_configs(db: AsyncSession = Depends(get_db)):
    service = SettingService(db)
    configs = await service.get_all_strategy_configs()
    items = [
        StrategyConfigResponse(
            id=c.id,
            name=c.name,
            display_name=c.display_name,
            category=c.category,
            config=c.config,
            is_active=c.is_active,
            color=c.color,
            sort_order=c.sort_order,
            scan_tag=c.scan_tag,
        )
        for c in configs
    ]
    return ListResponse(items=items)


@router.get("/engine-params", response_model=EngineParamsResponse)
async def get_engine_params(
    redis: aioredis.Redis = Depends(get_redis),
):
    """엔진 파라미터 (거래 비용, 장 마감 시간, 거래 가능 시간) 조회"""
    from app.common.market.hours import get_schedule_summary
    from app.external.kis.auth import get_trading_mode

    mode = await get_trading_mode(redis)
    return EngineParamsResponse(
        commission_rate=COMMISSION_RATE,
        tax_rate=TAX_RATE,
        eval_cooldown_sec=EVAL_COOLDOWN_SEC,
        market_open_buffer_min=MARKET_OPEN_BUFFER_MIN,
        market_close_exit_time=f"{MARKET_CLOSE_EXIT_HOUR}:{MARKET_CLOSE_EXIT_MIN:02d}",
        min_confidence=AI_BLOCK_MIN_CONFIDENCE,
        market_hours=get_schedule_summary(mode),
    )


@router.post("/strategy-configs", response_model=StrategyConfigResponse, status_code=201)
async def create_strategy_config(body: StrategyConfigCreateRequest, db: AsyncSession = Depends(get_db)):
    service = SettingService(db)
    config = await service.create_strategy_config(
        name=body.name,
        display_name=body.display_name,
        category=body.category,
        config=body.config,
        is_active=body.is_active,
    )
    return StrategyConfigResponse(
        id=config.id,
        name=config.name,
        display_name=config.display_name,
        category=config.category,
        config=config.config,
        is_active=config.is_active,
        color=config.color,
        sort_order=config.sort_order,
        scan_tag=config.scan_tag,
    )


@router.patch("/strategy-configs/{config_id}", response_model=StrategyConfigResponse)
async def update_strategy_config(
    config_id: str,
    body: StrategyConfigUpdateRequest,
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
):
    service = SettingService(db)
    updates = body.model_dump(exclude_none=True)
    config = await service.update_strategy_config(config_id, **updates)
    if not config:
        raise NotFoundError("Strategy config not found")
    if updates.get("is_active") is True and config.category == "strategy":
        from app.domains.setting.repositories import SettingRepository

        repo = SettingRepository(db)
        active_configs = await repo.find_active_strategy_configs("strategy")
        total_alloc = sum(c.config.get("capital_allocation_pct", 0) for c in active_configs)
        if total_alloc > 1.0:
            raise ValidationError(f"활성 전략의 자금 배분 합계가 100%를 초과합니다: {total_alloc:.0%}")

    # exit_rules 밸리데이션
    if updates.get("config") and config.category == "strategy":
        from app.worker.trading.exit import resolve_exit_config
        from app.worker.trading.exit.validator import validate_exit_rules

        exit_cfg = resolve_exit_config(
            config.config,
            strategy_type=config.config.get("strategy_type", ""),
        )
        _warnings, errors = validate_exit_rules(exit_cfg)
        if errors:
            raise ValidationError("; ".join(errors))

    # 전략 설정 변경 시 엔진 핫 리로드 신호 발행
    if config.category == "strategy":
        await redis.publish("engine:reload", f"config_changed:{config.name}")

    return StrategyConfigResponse(
        id=config.id,
        name=config.name,
        display_name=config.display_name,
        category=config.category,
        config=config.config,
        is_active=config.is_active,
    )


@router.post("/reset-defaults", status_code=200)
async def reset_settings_to_defaults(
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
):
    """전략 설정을 시스템 기본값으로 초기화"""
    await reset_to_defaults(db)
    await redis.publish("engine:reload", "reset_defaults")
    return {"message": "설정이 시스템 기본값으로 초기화되었습니다."}


@router.post(
    "/strategy-configs/{config_id}/scan",
    response_model=ScanTaskCreatedResponse,
    status_code=202,
    summary="전략 종목 스캔 비동기 실행",
)
async def run_strategy_scan(
    config_id: str,
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
):
    """전략의 종목 선정 스캔을 비동기로 요청합니다.

    Redis Pub/Sub을 통해 trading-engine 프로세스에서 스캔이 실행되며,
    결과는 GET /scan-tasks/{task_id}로 폴링하여 조회합니다.
    """
    from app.domains.setting.repositories import SettingRepository

    config = await SettingRepository(db).find_strategy_config_by_id(config_id)
    if not config:
        raise NotFoundError("Strategy config not found")

    strategy_type = config.config.get("strategy_type", "")
    supported = {"swing_rsi_momentum", "swing", "closing_price", "breakout", "pullback"}
    if strategy_type not in supported:
        raise ValidationError(f"스캔을 지원하지 않는 전략입니다: {strategy_type}")

    task_id = str(uuid.uuid4())
    task_data = {
        "task_id": task_id,
        "config_id": config_id,
        "strategy_type": strategy_type,
        "config": config.config,
        "status": "pending",
    }
    await redis.setex(f"{SCAN_TASK_KEY_PREFIX}{task_id}", SCAN_TASK_TTL, json.dumps(task_data))
    await redis.publish(SCAN_REQUEST_CHANNEL, task_id)

    return ScanTaskCreatedResponse(task_id=task_id, status="pending")


@router.get(
    "/scan-tasks/{task_id}",
    response_model=ScanTaskResponse,
    summary="스캔 태스크 상태 조회",
)
async def get_scan_task(
    task_id: str,
    redis: aioredis.Redis = Depends(get_redis),
):
    """비동기 스캔 태스크의 현재 상태와 결과를 조회합니다."""
    raw = await redis.get(f"{SCAN_TASK_KEY_PREFIX}{task_id}")
    if not raw:
        raise NotFoundError("Scan task not found or expired")

    task_data = json.loads(raw)
    result = task_data.get("result")
    scan_result = ScanResponse(**result) if result else None

    return ScanTaskResponse(
        task_id=task_data["task_id"],
        status=task_data["status"],
        result=scan_result,
        error=task_data.get("error"),
    )


async def _run_rsi_scan(
    db: AsyncSession,
    redis: aioredis.Redis,
    cfg: dict,
) -> ScanResponse:
    from app.external.kis.auth import get_trading_mode
    from app.worker.trading.strategy.swing.rsi_scan_service import RsiMomentumScanService

    trading_mode = await get_trading_mode(redis)
    svc = RsiMomentumScanService(db, redis, cfg)
    candidates = await svc.run()
    actionable = [c for c in candidates if c.ai_verdict != "already_registered"]
    universe_limit = int(cfg.get("scan_universe_limit", 0)) or len(candidates)
    await _record_manual_scan(db, "swing_rsi_momentum", actionable, universe_limit, trading_mode)

    return ScanResponse(
        strategy_type="swing_rsi_momentum",
        count=len(actionable),
        candidates=[
            ScanCandidateResponse(
                stock_code=c.stock_code,
                corp_name=c.corp_name,
                score=int(c.momentum_score),
                headline=f"RSI={c.rsi:.1f} {'BB상단=' + f'{c.bb_upper:,.0f}' if c.bb_upper else ''}",
                detail=c.detail,
                tags=[
                    *(["신규 크로스"] if c.is_new_crossover else ["지속"]),
                    f"3M {c.performance_3m:+.1%}",
                    *(["기등록"] if c.ai_verdict == "already_registered" else []),
                    *(["AI차단"] if c.ai_verdict == "skip" else []),
                ],
                is_actionable=c.ai_verdict not in ("already_registered", "skip"),
            )
            for c in candidates
        ],
    )


async def _run_ma20_pullback_scan(
    db: AsyncSession,
    redis: aioredis.Redis,
    cfg: dict,
) -> ScanResponse:
    """MA20 눌림목 + 거래량 동반 반등 수동 스캔."""
    from app.worker.trading.strategy.swing.ma20_pullback_scan_service import (
        Ma20PullbackScanService,
    )

    svc = Ma20PullbackScanService(db, redis, cfg)
    candidates = await svc.run()
    actionable = [c for c in candidates if c.ai_verdict != "already_registered"]

    return ScanResponse(
        strategy_type="swing_ma20_pullback",
        count=len(actionable),
        candidates=[
            ScanCandidateResponse(
                stock_code=c.stock_code,
                corp_name=c.corp_name,
                score=int(c.momentum_score),
                headline=(f"MA20 {c.ma20_diff_pct:+.2%} · vol {c.volume_ratio:.2f}× · 반등 +{c.rebound_pct:.2%}"),
                detail=c.detail,
                tags=[
                    f"점수 {c.momentum_score:.0f}",
                    f"거래량 {c.volume_ratio:.2f}×",
                    *(["기등록"] if c.ai_verdict == "already_registered" else []),
                ],
                is_actionable=c.ai_verdict != "already_registered",
            )
            for c in candidates
        ],
    )


async def _run_closing_scan(
    db: AsyncSession,
    redis: aioredis.Redis,
    cfg: dict,
    strategy_type: str,
) -> ScanResponse:
    """종가베팅/돌파추격 수동 스캔"""
    from app.external.kis.auth import get_trading_mode
    from app.external.kis.factory import create_kis_stock

    trading_mode = await get_trading_mode(redis)
    kis_stock = await create_kis_stock(redis)
    scanner_cfg = cfg.get("scanner", {})

    if strategy_type == "breakout":
        from app.worker.trading.strategy.closing_price.breakout_scanner import BreakoutScanner

        scanner = BreakoutScanner(scanner_cfg)
    else:
        from app.worker.trading.strategy.closing_price.scanner import ClosingPriceScanner

        scanner = ClosingPriceScanner(scanner_cfg)

    candidates, diagnostics = await scanner.scan_with_diagnostics(kis_stock)
    await _record_manual_scan(db, strategy_type, candidates, diagnostics.total_checked, trading_mode)
    await _register_manual_scan_disclosures(db, strategy_type, candidates, trading_mode)

    return ScanResponse(
        strategy_type=strategy_type,
        count=len(candidates),
        candidates=[
            ScanCandidateResponse(
                stock_code=c.stock_code,
                corp_name=c.stock_name,
                score=int(clamp_score_100(c.score) or 0),
                headline=c.detail[:60],
                detail=c.detail,
                tags=[
                    f"거래량비={c.volume_ratio:.0%}" if hasattr(c, "volume_ratio") else "",
                    f"점수={c.score:.0f}",
                ],
                is_actionable=True,
            )
            for c in candidates
        ],
    )


async def _run_disclosure_scan(db: AsyncSession, redis: aioredis.Redis, cfg: dict) -> ScanResponse:
    from app.external.kis.auth import get_trading_mode
    from app.external.kis.factory import create_kis_stock
    from app.worker.trading.strategy.swing.disclosure_scan_service import DisclosureScanService

    mode = await get_trading_mode(redis)
    kis_stock = await create_kis_stock(redis)
    svc = DisclosureScanService(db, cfg, trading_mode=mode, kis_stock=kis_stock)
    candidates = await svc.run()
    actionable = [c for c in candidates if c.is_actionable]
    await _record_manual_scan(db, "swing", actionable, len(candidates), mode)

    return ScanResponse(
        strategy_type="swing",
        count=len(actionable),
        candidates=[
            ScanCandidateResponse(
                stock_code=c.stock_code,
                corp_name=c.corp_name,
                score=c.ai_score,
                headline=c.report_nm[:60],
                detail=c.reasoning,
                tags=[
                    c.event_type,
                    c.sentiment,
                    *(["매수후보"] if c.is_actionable else ["미달"]),
                ],
                is_actionable=c.is_actionable,
            )
            for c in candidates
        ],
    )


async def _run_pullback_scan(
    db: AsyncSession,
    redis: aioredis.Redis,
    cfg: dict,
) -> ScanResponse:
    """눌림목 반등 수동 스캔"""
    from app.external.kis.auth import get_trading_mode
    from app.external.kis.factory import create_kis_stock
    from app.worker.trading.strategy.pullback.scanner import PullbackScanner

    trading_mode = await get_trading_mode(redis)
    kis_stock = await create_kis_stock(redis)
    scanner_cfg = cfg.get("scanner", {})
    scanner = PullbackScanner(scanner_cfg)
    candidates, diagnostics = await scanner.scan_with_diagnostics(kis_stock)
    await _record_manual_scan(db, "pullback", candidates, diagnostics.total_checked, trading_mode)
    await _register_manual_scan_disclosures(db, "pullback", candidates, trading_mode)

    return ScanResponse(
        strategy_type="pullback",
        count=len(candidates),
        candidates=[
            ScanCandidateResponse(
                stock_code=c.stock_code,
                corp_name=c.stock_name,
                score=int(clamp_score_100(c.score) or 0),
                headline=c.detail[:60],
                detail=c.detail,
                tags=[
                    f"눌림={c.pullback_pct:.1%}",
                    f"급등={c.high_change_pct:+.1%}",
                    f"점수={c.score:.0f}",
                ],
                is_actionable=True,
            )
            for c in candidates
        ],
    )


_MANUAL_SCAN_PREFIX_BY_STRATEGY = {
    "closing_price": "closing",
    "breakout": "breakout",
    "pullback": "pullback",
}
_MANUAL_SCAN_TAG_BY_STRATEGY = {
    "closing_price": "[종가베팅]",
    "breakout": "[돌파추격]",
    "pullback": "[눌림목반등]",
}


async def _register_manual_scan_disclosures(
    db: AsyncSession,
    strategy_type: str,
    candidates: list,
    trading_mode: str,
) -> int:
    """수동 스캔 결과를 Disclosure에 등록하여 entry 흐름이 픽업하게 한다.

    자동 스캔(engine._scan_candidates)의 Disclosure 저장 로직과 동일 구조이며,
    rcept_no가 같은 prefix(`closing|breakout|pullback`)를 사용해 entry 흐름의
    `Disclosure.rcept_no.like(f"{prefix}_%_{today}")` 패턴에 매칭되도록 한다.

    중복 방지: 같은 날 같은 종목이 자동 스캔으로 이미 등록되어 있으면 skip.
    UPSERT 대신 사전 SELECT — `(rcept_no, trading_mode)` unique 제약 충돌 회피.
    """
    from datetime import datetime

    from sqlalchemy import select

    from app.common.market.timezone import KST
    from app.common.stock.resolver import ensure_stock_registered
    from app.domains.disclosure.models import Disclosure
    from app.domains.setting.repositories import SettingRepository

    if not candidates or strategy_type not in _MANUAL_SCAN_PREFIX_BY_STRATEGY:
        return 0

    prefix = _MANUAL_SCAN_PREFIX_BY_STRATEGY[strategy_type]
    tag = _MANUAL_SCAN_TAG_BY_STRATEGY[strategy_type]
    today_str = datetime.now(KST).strftime("%Y%m%d")
    strategy_config_id = await SettingRepository(db).find_config_id_by_strategy_type(strategy_type)

    existing = await db.execute(
        select(Disclosure.stock_code).where(
            Disclosure.rcept_no.like(f"{prefix}_%_{today_str}"),
            Disclosure.trading_mode == trading_mode,
        )
    )
    already = {row[0] for row in existing.all()}

    registered = 0
    for c in candidates:
        if c.stock_code in already:
            continue
        normalized_score = int(clamp_score_100(c.score) or 0)
        await ensure_stock_registered(db, c.stock_code, c.stock_name)
        db.add(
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
                trading_mode=trading_mode,
            )
        )
        registered += 1
    await db.commit()
    return registered


async def _record_manual_scan(
    db: AsyncSession,
    strategy_type: str,
    candidates: list,
    total_checked: int,
    trading_mode: str,
) -> None:
    """수동 스캔 결과를 scan_log + scan_detail에 기록.

    자동 스캔(engine._scan_candidates)과 동일 구조로 분석 페이지에 노출되도록 한다.
    message에 "(수동)" 접두사로 자동/수동 구분.
    """
    from uuid import uuid4

    from app.common.logging.scan_detail_logger import record_scan_detail
    from app.common.logging.scan_logger import record_scan
    from app.domains.setting.repositories import SettingRepository

    strategy_config_id = await SettingRepository(db).find_config_id_by_strategy_type(strategy_type)
    status = "no_data" if not candidates else "success"
    message = f"(수동) {total_checked}종목 스캔 → {len(candidates)}건 후보"
    scan_log = await record_scan(
        db,
        strategy_type,
        total_checked=total_checked,
        candidates_found=len(candidates),
        candidates_passed=len(candidates),
        filter_passed=len(candidates),
        status=status,
        message=message,
        strategy_config_id=strategy_config_id,
        trading_mode=trading_mode,
    )
    if scan_log is None:
        return  # 기록 실패 — 수동 스캔 결과 scan_detail 기록 스킵
    for c in candidates:
        await record_scan_detail(
            db,
            scan_log_id=scan_log.id,
            stock_code=c.stock_code,
            stock_name=getattr(c, "stock_name", "") or getattr(c, "corp_name", ""),
            phase="candidate",
            score=getattr(c, "score", None) or getattr(c, "ai_score", None),
            detail=(getattr(c, "detail", "") or getattr(c, "reasoning", ""))[:200],
            trading_mode=trading_mode,
            strategy_type=strategy_type,
            pipeline_id=str(uuid4()),
        )
    await db.commit()
