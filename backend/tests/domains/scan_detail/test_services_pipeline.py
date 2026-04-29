"""ScanDetailService.get_pipeline_entries 단위 테스트"""

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from app.domains.scan_detail.services import ScanDetailService


def _entry(stock_code: str, phase: str, created_at: datetime, _id: str = "e1"):
    return SimpleNamespace(
        id=_id,
        scan_log_id="log-1",
        stock_code=stock_code,
        stock_name="삼성전자",
        phase=phase,
        signals=None,
        block_reason=None,
        score=None,
        detail="",
        ai_decision_id=None,
        price_at_event=None,
        price_after_5m=None,
        price_after_10m=None,
        context=None,
        strategy_type="swing",
        pipeline_id="pipe-1",
        created_at=created_at,
    )


def _disclosure(stock_code: str, ai_score: float = 75.0):
    return SimpleNamespace(
        id="d-" + stock_code,
        stock_code=stock_code,
        ai_score=ai_score,
        entry_score=ai_score,
        ai_reasoning="긍정 공시",
        exclude_reason=None,
    )


@pytest.mark.asyncio
async def test_get_pipeline_entries_merges_disclosure_fields(monkeypatch):
    now = datetime(2026, 4, 15, 10, 0, 0)
    entries = [
        _entry("005930", "candidate", now, _id="e1"),
        _entry("005930", "entry", now + timedelta(minutes=2), _id="e2"),
    ]

    service = ScanDetailService.__new__(ScanDetailService)
    service._repo = SimpleNamespace(find_by_pipeline=lambda pid, **kw: _async_return(entries))
    service._disclosure_repo = SimpleNamespace(
        find_latest_by_stock_codes=lambda codes, before=None: _async_return({"005930": _disclosure("005930")})
    )

    result = await service.get_pipeline_entries("pipe-1")

    assert len(result) == 2
    assert all(r.ai_score == 75.0 for r in result)
    assert all(r.ai_reasoning == "긍정 공시" for r in result)
    assert result[0].phase == "candidate"
    assert result[1].phase == "entry"


@pytest.mark.asyncio
async def test_get_pipeline_entries_returns_null_disclosure_fields_when_no_match(monkeypatch):
    now = datetime(2026, 4, 15, 10, 0, 0)
    entries = [_entry("000660", "signal", now)]

    service = ScanDetailService.__new__(ScanDetailService)
    service._repo = SimpleNamespace(find_by_pipeline=lambda pid, **kw: _async_return(entries))
    service._disclosure_repo = SimpleNamespace(find_latest_by_stock_codes=lambda codes, before=None: _async_return({}))

    result = await service.get_pipeline_entries("pipe-1")

    assert len(result) == 1
    assert result[0].disclosure_id is None
    assert result[0].ai_score is None
    assert result[0].ai_reasoning is None
    assert result[0].exclude_reason is None


@pytest.mark.asyncio
async def test_get_pipeline_entries_empty_when_no_entries():
    service = ScanDetailService.__new__(ScanDetailService)
    service._repo = SimpleNamespace(find_by_pipeline=lambda pid, **kw: _async_return([]))
    service._disclosure_repo = SimpleNamespace(find_latest_by_stock_codes=lambda codes, before=None: _async_return({}))

    result = await service.get_pipeline_entries("missing")
    assert result == []


@pytest.mark.asyncio
async def test_get_pipeline_entries_passes_scan_log_id_to_repo():
    """scan_log_id 인자가 repository 까지 그대로 전달된다."""
    captured: dict = {}

    async def fake_find(pid: str, scan_log_id: str | None = None):
        captured["pid"] = pid
        captured["scan_log_id"] = scan_log_id
        return []

    service = ScanDetailService.__new__(ScanDetailService)
    service._repo = SimpleNamespace(find_by_pipeline=fake_find)
    service._disclosure_repo = SimpleNamespace(find_latest_by_stock_codes=lambda codes, before=None: _async_return({}))

    await service.get_pipeline_entries("pipe-9", scan_log_id="log-42")

    assert captured == {"pid": "pipe-9", "scan_log_id": "log-42"}


async def _async_return(value):
    return value
