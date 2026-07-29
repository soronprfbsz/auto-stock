"""PullbackScanner — 파생ETF/인버스/레버리지/ETN universe 제외 검증.

눌림목반등(pullback)도 breakout/closing_price 와 같은 KIS 순위분석 API 로 universe 를
만들면서 DerivativeEtfFilter 가 빠져 있었다. 2026-07-29 라이브에서 114800(KODEX 인버스)
가 pullback 후보로 선정돼 대표까지 차지했고, 매수는 "파생ETF 거래 불가"로 10회 연속
실패했다(scan_detail order_failed ×10).
"""

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.external.kis.models import RankItem
from app.worker.trading.strategy.pullback.scanner import PullbackScanner


def _rank_item(code: str, name: str) -> RankItem:
    return RankItem(
        stock_code=code,
        stock_name=name,
        current_price=10_000,
        change_rate=15.0,
        volume=500,
        prev_volume=1_000,
    )


@pytest.mark.asyncio
async def test_derivative_etf_excluded_from_universe():
    scanner = PullbackScanner()
    items = [
        _rank_item("005930", "삼성전자"),  # 일반주 — universe 통과(이후 _evaluate)
        _rank_item("114800", "KODEX 인버스"),  # 인버스 — 제외 (2026-07-29 실제 유입)
        _rank_item("122630", "KODEX 레버리지"),  # 레버리지 — 제외
        _rank_item("0167A0", "SOL AI반도체TOP2플러스"),  # 레터코드 — 제외
    ]
    kis = MagicMock()
    kis.get_change_rank = AsyncMock(return_value=items)
    kis.get_volume_rank = AsyncMock(return_value=[])

    evaluated: list[str] = []

    async def _fake_daily(code, period="D"):
        evaluated.append(code)
        return []

    kis.get_daily_price = _fake_daily

    _, diagnostics = await scanner.scan_with_diagnostics(kis)

    assert diagnostics.rejection_counts.get("derivative_etf") == 3
    assert evaluated == ["005930"]


@pytest.mark.asyncio
async def test_plain_etf_still_passes_filter():
    scanner = PullbackScanner()
    kis = MagicMock()
    kis.get_change_rank = AsyncMock(return_value=[_rank_item("396500", "TIGER 반도체TOP10")])
    kis.get_volume_rank = AsyncMock(return_value=[])
    evaluated: list[str] = []

    async def _fake_daily(code, period="D"):
        evaluated.append(code)
        return []

    kis.get_daily_price = _fake_daily

    _, diagnostics = await scanner.scan_with_diagnostics(kis)

    assert diagnostics.rejection_counts.get("derivative_etf", 0) == 0
    assert evaluated == ["396500"]
