"""스크리닝 로그 기록 유틸 — 모든 전략 스캔 서비스에서 사용"""

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.scan_log.models import ScanLog

logger = structlog.get_logger()


async def record_scan(
    db: AsyncSession,
    strategy_type: str,
    total_checked: int = 0,
    candidates_found: int = 0,
    filter_passed: int = 0,
    candidates_passed: int = 0,
    status: str = "success",
    message: str = "",
    strategy_config_id: str | None = None,
    trading_mode: str = "mock",
) -> ScanLog | None:
    """스크리닝 결과를 scan_log 테이블에 기록.

    commit 실패 시 None 반환 — 호출자는 이후 scan_detail 기록 등을 건너뛰어야 한다.
    이전 동작 (id=None인 ScanLog 반환) 은 NOT NULL 제약 위반을 유발해 세션을 파탄시킴.
    """
    log = ScanLog(
        strategy_config_id=strategy_config_id,
        strategy_type=strategy_type,
        total_checked=total_checked,
        candidates_found=candidates_found,
        filter_passed=filter_passed,
        candidates_passed=candidates_passed,
        status=status,
        message=message,
        trading_mode=trading_mode,
    )
    db.add(log)
    try:
        await db.commit()
        await db.refresh(log)
    except Exception as e:
        await db.rollback()
        logger.warning("scan_log 기록 실패", strategy=strategy_type, error=str(e))
        return None
    return log
