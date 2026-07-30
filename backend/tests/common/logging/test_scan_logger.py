"""record_scan 의 commit 실패 시 None 반환 contract 검증.

이전 동작은 id=None 인 ScanLog 객체 반환 → caller 가 truthy check 만 하면
NOT NULL 위반으로 세션 파탄. 이번 수정으로 None 반환하여 호출자가 명확히 분기.
"""

from __future__ import annotations

from datetime import datetime, timezone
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
async def test_record_scan_stamps_scanned_at_in_python():
    """scanned_at 을 파이썬에서 명시 기록한다.

    DB server_default now() 는 **트랜잭션 시작 시각**이라, 세션이 오래 열려 있는
    워커(예: free_issue 엔진은 장중 SELECT 로 트랜잭션을 열고 다음날 아침 폴링에서
    INSERT)에서는 스캔 시각이 수 시간~수 일 과거로 찍혀 스캔 이력이 왜곡된다.
    """
    db = MagicMock()
    db.add = MagicMock()
    db.commit = AsyncMock()
    db.refresh = AsyncMock()

    before = datetime.now(timezone.utc)
    log = await record_scan(db, "free_issue")
    after = datetime.now(timezone.utc)

    assert log is not None
    assert log.scanned_at is not None, "server_default 에 의존하면 트랜잭션 시각으로 찍힌다"
    assert log.scanned_at.tzinfo is not None
    assert before <= log.scanned_at <= after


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
