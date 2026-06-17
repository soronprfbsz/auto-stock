"""DayTradingScanner — 파생ETF/인버스/레버리지 universe 제외 검증.

daytrading 후보는 KIS 순위분석 API를 직접 쓰는데(스크리너 미경유), 순위 API는
파생ETF·ETN·인버스·레버리지를 걸러주지 않아 252670(KODEX 200선물인버스2X) 같은
매매 불가 종목이 후보로 유입됐다(2026-06-17 분석). scalping_vwap 에 쓰는
DerivativeEtfFilter 를 daytrading 스캐너에도 적용해 universe 단계에서 제외한다.
"""

from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.external.kis.models import RankItem
from app.worker.trading.strategy.daytrading.scanner import DayTradingScanner


def _rank_item(code: str, name: str) -> RankItem:
    # change_rate 5% → [0.02, 0.10] 통과, prev/today 로 RVOL 통과시킴.
    return RankItem(
        stock_code=code,
        stock_name=name,
        current_price=10_000,
        change_rate=5.0,
        volume=3_000_000,
        prev_volume=1_000_000,
    )


def _make_kis(items: list[RankItem]) -> MagicMock:
    kis = MagicMock()
    kis.get_change_rank = AsyncMock(return_value=items)
    kis.get_volume_rank = AsyncMock(return_value=[])
    price = MagicMock()
    price.current_price = 10_000
    price.trading_value = 50_000_000_000  # ≥ min_trading_value(30B)
    kis.get_price = AsyncMock(return_value=price)
    asking = MagicMock()
    asking.ask_prices = [10_010]
    asking.bid_prices = [10_000]  # spread 0.1% ≤ 1%
    kis.get_asking_price = AsyncMock(return_value=asking)
    return kis


@pytest.mark.asyncio
async def test_derivative_etf_excluded_from_candidates():
    scanner = DayTradingScanner()
    items = [
        _rank_item("005930", "삼성전자"),  # 일반주 — 통과
        _rank_item("252670", "KODEX 200선물인버스2X"),  # 파생ETF — 제외
        _rank_item("233740", "KODEX 코스닥150레버리지"),  # 레버리지 — 제외
    ]
    kis = _make_kis(items)
    # 15:30 → 장 경과율 1.0, RVOL = today/prev = 3.0 ≥ 2.0
    now = datetime(2026, 6, 17, 15, 30)

    candidates, rejections, _ = await scanner.scan(kis, now=now)

    codes = {c.stock_code for c in candidates}
    assert "005930" in codes
    assert "252670" not in codes
    assert "233740" not in codes
    assert rejections["derivative_etf"] == 2
