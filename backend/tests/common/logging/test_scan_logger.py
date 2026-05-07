"""record_scan 의 commit 실패 시 None 반환 contract 검증.

이전 동작은 id=None 인 ScanLog 객체 반환 → caller 가 truthy check 만 하면
NOT NULL 위반으로 세션 파탄. 이번 수정으로 None 반환하여 호출자가 명확히 분기.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.common.logging.scan_logger import record_scan
from app.domains.scan_log.models import ScanLog


@pytest.mark.asyncio
async def test_record_scan_returns_log_on_success():
    db = MagicMock()
    db.add = MagicMock()
    db.commit = AsyncMock()

    async def fake_refresh(obj):
        obj.id = "fake-uuid-123"

    db.refresh = AsyncMock(side_effect=fake_refresh)

    log = await record_scan(db, "scalping", total_checked=10, candidates_passed=2)

    assert log is not None
    assert log.id == "fake-uuid-123"
    assert log.strategy_type == "scalping"
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_record_scan_returns_none_on_commit_failure():
    """commit 실패 시 None 반환 + db.rollback() 호출. 이전엔 id=None 객체 반환했음."""
    db = MagicMock()
    db.add = MagicMock()
    db.commit = AsyncMock(side_effect=Exception("simulated commit failure"))
    db.rollback = AsyncMock()

    log = await record_scan(db, "scalping")

    assert log is None
    db.rollback.assert_awaited_once()


@pytest.mark.asyncio
async def test_record_scan_returns_none_on_refresh_failure():
    """refresh 실패도 None 반환 — id 미세팅 상태로 객체 반환 방지."""
    db = MagicMock()
    db.add = MagicMock()
    db.commit = AsyncMock()
    db.refresh = AsyncMock(side_effect=Exception("simulated refresh failure"))
    db.rollback = AsyncMock()

    log = await record_scan(db, "swing")

    assert log is None
    db.rollback.assert_awaited_once()
