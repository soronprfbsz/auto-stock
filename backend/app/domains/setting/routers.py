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
    response_model=ScanResponse,
    summary="전략 종목 스캔 수동 실행",
)
async def run_strategy_scan(
    config_id: str,
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
):
    """전략의 종목 선정 스캔을 수동으로 실행합니다.
    장 마감 후 언제든 실행 가능하며, 결과는 공시 분석 목록에 저장됩니다.
    strategy_type에 따라 공시 스캔 또는 RSI 모멘텀 스캔이 실행됩니다.
    """
    from app.domains.setting.repositories import SettingRepository

    config = await SettingRepository(db).find_strategy_config_by_id(config_id)
    if not config:
        raise NotFoundError("Strategy config not found")

    strategy_type = config.config.get("strategy_type", "")

    if strategy_type == "swing_rsi_momentum":
        return await _run_rsi_scan(db, redis, config.config)
    elif strategy_type == "swing":
        return await _run_disclosure_scan(db, redis, config.config)
    elif strategy_type in ("closing_price", "breakout"):
        return await _run_closing_scan(db, redis, config.config, strategy_type)
    elif strategy_type == "pullback":
        return await _run_pullback_scan(db, redis, config.config)
    else:
        raise ValidationError(f"스캔을 지원하지 않는 전략입니다: {strategy_type}")


async def _run_rsi_scan(
    db: AsyncSession,
    redis: aioredis.Redis,
    cfg: dict,
) -> ScanResponse:
    from app.worker.trading.strategy.swing.rsi_scan_service import RsiMomentumScanService

    svc = RsiMomentumScanService(db, redis, cfg)
    candidates = await svc.run()

    return ScanResponse(
        strategy_type="swing_rsi_momentum",
        count=len([c for c in candidates if c.ai_verdict != "already_registered"]),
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


async def _run_closing_scan(
    db: AsyncSession,
    redis: aioredis.Redis,
    cfg: dict,
    strategy_type: str,
) -> ScanResponse:
    """종가베팅/돌파추격 수동 스캔"""
    from app.external.kis.factory import create_kis_stock

    kis_stock = await create_kis_stock(redis)
    scanner_cfg = cfg.get("scanner", {})

    if strategy_type == "breakout":
        from app.worker.trading.strategy.closing_price.breakout_scanner import BreakoutScanner

        scanner = BreakoutScanner(scanner_cfg)
    else:
        from app.worker.trading.strategy.closing_price.scanner import ClosingPriceScanner

        scanner = ClosingPriceScanner(scanner_cfg)

    candidates = await scanner.scan(kis_stock)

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
    from app.worker.trading.strategy.swing.disclosure_scan_service import DisclosureScanService

    mode = await get_trading_mode(redis)
    svc = DisclosureScanService(db, cfg, trading_mode=mode)
    candidates = await svc.run()

    return ScanResponse(
        strategy_type="swing",
        count=len([c for c in candidates if c.is_actionable]),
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
    from app.external.kis.factory import create_kis_stock
    from app.worker.trading.strategy.pullback.scanner import PullbackScanner

    kis_stock = await create_kis_stock(redis)
    scanner_cfg = cfg.get("scanner", {})
    scanner = PullbackScanner(scanner_cfg)
    candidates = await scanner.scan(kis_stock)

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
