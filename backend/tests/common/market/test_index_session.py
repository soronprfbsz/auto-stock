from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest

from app.common.market.index_session import IndexSession, IndexSessionProvider


@pytest.mark.asyncio
async def test_fetch_caches_within_ttl():
    client = AsyncMock()
    client.get_index_change_rate = AsyncMock(side_effect=[-1.42, -0.85])
    now = datetime(2026, 4, 28, 6, 20, 0, tzinfo=timezone.utc)
    provider = IndexSessionProvider(client, ttl=timedelta(minutes=5), now_fn=lambda: now)

    first = await provider.fetch()
    second = await provider.fetch()

    assert first == IndexSession(kospi_change_pct=-1.42, kosdaq_change_pct=-0.85)
    assert second == first
    assert client.get_index_change_rate.await_count == 2  # 첫 fetch만, KOSPI + KOSDAQ 두 번


@pytest.mark.asyncio
async def test_fetch_refreshes_after_ttl():
    client = AsyncMock()
    client.get_index_change_rate = AsyncMock(side_effect=[-1.42, -0.85, +0.30, +0.10])
    base = datetime(2026, 4, 28, 6, 20, 0, tzinfo=timezone.utc)
    times = iter([base, base + timedelta(minutes=6)])
    provider = IndexSessionProvider(client, ttl=timedelta(minutes=5), now_fn=lambda: next(times))

    first = await provider.fetch()
    second = await provider.fetch()

    assert first.kospi_change_pct == -1.42
    assert second.kospi_change_pct == +0.30
    assert client.get_index_change_rate.await_count == 4


@pytest.mark.asyncio
async def test_fetch_returns_none_session_on_kis_failure(caplog):
    client = AsyncMock()
    client.get_index_change_rate = AsyncMock(side_effect=RuntimeError("KIS down"))
    now = datetime(2026, 4, 28, 6, 20, 0, tzinfo=timezone.utc)
    provider = IndexSessionProvider(client, ttl=timedelta(minutes=5), now_fn=lambda: now)

    result = await provider.fetch()

    assert result == IndexSession(kospi_change_pct=None, kosdaq_change_pct=None)
