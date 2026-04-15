from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.external.kis.domestic_stock import KisDomesticStock


def _minute(time_str: str):
    return SimpleNamespace(time=time_str)


@pytest.mark.asyncio
async def test_get_today_full_minutes_uses_contiguous_time_windows():
    client = MagicMock()
    client.auth = SimpleNamespace(account_no="12345678-01")
    stock = KisDomesticStock(client)

    # KIS output2는 최신→과거 순서
    batch1 = [_minute("100600"), _minute("100500"), _minute("100400"), _minute("093700")]
    batch2 = [_minute("093600"), _minute("093500"), _minute("093400"), _minute("090700")]
    batch3 = [_minute("090600"), _minute("090500"), _minute("090100"), _minute("090000")]
    stock.get_minute_chart = AsyncMock(side_effect=[batch1, batch2, batch3])

    result = await stock.get_today_full_minutes("050890")

    assert stock.get_minute_chart.await_count == 3
    await_args = [c.kwargs["start_time"] for c in stock.get_minute_chart.await_args_list]
    assert await_args[1] == "093600"  # earliest=09:37:00 -> 1분 감소
    assert await_args[2] == "090600"  # earliest=09:07:00 -> 1분 감소
    assert result[0].time == "090000"
    assert result[-1].time == "100600"
