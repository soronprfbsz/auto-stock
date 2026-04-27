"""스크리닝 종목별 상세 기록 유틸 — 모든 전략에서 공통 사용"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.scan_detail.models import ScanDetail


async def record_scan_detail(
    db: AsyncSession,
    scan_log_id: str,
    stock_code: str,
    stock_name: str,
    phase: str,
    signals: list[str] | None = None,
    block_reason: str | None = None,
    score: float | None = None,
    detail: str = "",
    ai_decision_id: str | None = None,
    trading_mode: str = "mock",
    *,
    price_at_event: int | None = None,
    context: dict | None = None,
    strategy_type: str | None = None,
    pipeline_id: str | None = None,
) -> ScanDetail:
    """종목별 스크리닝 상세를 scan_detail 테이블에 기록

    price_at_event: 해당 시점의 현재가 (전략 사후 분석용)
    context: 진입 판단 맥락 {vwap, high, pullback_pct, volume_ratio, ...}
    strategy_type: 전략 타입 (scan_log JOIN 없이 직접 조회 가능)
    """
    record = ScanDetail(
        scan_log_id=scan_log_id,
        stock_code=stock_code,
        stock_name=stock_name,
        phase=phase,
        signals=signals,
        block_reason=block_reason[:2000] if block_reason else None,
        score=score,
        detail=detail[:500] if detail else "",
        ai_decision_id=ai_decision_id,
        price_at_event=price_at_event,
        context=context,
        strategy_type=strategy_type,
        pipeline_id=pipeline_id,
        trading_mode=trading_mode,
    )
    db.add(record)
    return record


async def resolve_latest_pipeline(
    db: AsyncSession,
    stock_code: str,
    strategy_type: str,
    trading_mode: str,
) -> tuple[str | None, str | None]:
    """해당 종목의 가장 최근 ai_pass 파이프라인 (scan_log_id, pipeline_id) 조회.

    매수 단계 로깅 시 기존 스캔 파이프라인에 이어 붙이기 위해 사용.
    ai_pass가 없으면 candidate에서 조회 (scanner만 통과한 경우 — score_pass와도 호환).
    """
    for phase in ("ai_pass", "candidate"):
        row = (
            await db.execute(
                select(ScanDetail.scan_log_id, ScanDetail.pipeline_id)
                .where(
                    ScanDetail.stock_code == stock_code,
                    ScanDetail.strategy_type == strategy_type,
                    ScanDetail.phase == phase,
                    ScanDetail.trading_mode == trading_mode,
                    ScanDetail.pipeline_id.isnot(None),
                )
                .order_by(ScanDetail.created_at.desc())
                .limit(1)
            )
        ).first()
        if row:
            return row.scan_log_id, row.pipeline_id
    return None, None


async def record_entry_detail(
    db: AsyncSession,
    stock_code: str,
    stock_name: str,
    strategy_type: str,
    phase: str,
    trading_mode: str,
    *,
    block_reason: str | None = None,
    detail: str = "",
    price_at_event: int | None = None,
    score: float | None = None,
    context: dict | None = None,
) -> None:
    """매수 단계 이벤트를 기존 ai_pass 파이프라인에 이어 기록.

    scheduled 전략(swing/breakout/closing_price/pullback)의 entry/entry_rejected/
    max_holdings_block/price_block/risk_block/already_holding 등 매수 경로 phase 기록용.

    파이프라인 매칭 실패 시(이전 스캔 없음) 조용히 무시.
    """
    scan_log_id, pipeline_id = await resolve_latest_pipeline(db, stock_code, strategy_type, trading_mode)
    if not scan_log_id or not pipeline_id:
        return
    await record_scan_detail(
        db,
        scan_log_id=scan_log_id,
        stock_code=stock_code,
        stock_name=stock_name,
        phase=phase,
        block_reason=block_reason,
        detail=detail,
        price_at_event=price_at_event,
        score=score,
        trading_mode=trading_mode,
        strategy_type=strategy_type,
        pipeline_id=pipeline_id,
        context=context,
    )
    await db.commit()
