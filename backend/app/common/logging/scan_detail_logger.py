"""스크리닝 종목별 상세 기록 유틸 — 모든 전략에서 공통 사용"""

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
