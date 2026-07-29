"""BreakoutScanner — 파생ETF/인버스/레버리지/ETN universe 제외 검증.

돌파추격(breakout)은 ClosingPriceScanner 와 같은 KIS 순위분석 API(등락률+거래량 rank)
로 universe 를 만드는데, 정작 DerivativeEtfFilter 는 ClosingPriceScanner 에만 걸려
있었다. 2026-07-29 라이브에서 breakout 후보 2건이 전부 인버스 ETF(114800 KODEX 인버스,
251340 KODEX 코스닥150선물인버스)로 채워졌고, 주문은 KIS 가 "파생ETF 미 신청(선택확인서
미 징구) 계좌는 파생ETF 거래가 불가합니다" 로 거부해 10회 재시도만 반복했다.
"""

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.external.kis.models import RankItem
from app.worker.trading.strategy.closing_price.breakout_scanner import BreakoutScanner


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
    scanner = BreakoutScanner()
    items = [
        _rank_item("005930", "삼성전자"),  # 일반주 — universe 통과(이후 _evaluate)
        _rank_item("114800", "KODEX 인버스"),  # 인버스 — 제외 (2026-07-29 실제 유입)
        _rank_item("251340", "KODEX 코스닥150선물인버스"),  # 인버스/선물 — 제외
        _rank_item("0167A0", "SOL AI반도체TOP2플러스"),  # 레터코드 — 제외
    ]
    kis = MagicMock()
    kis.get_change_rank = AsyncMock(return_value=items)
    kis.get_volume_rank = AsyncMock(return_value=[])

    # 제외된 종목은 _evaluate(get_daily_price) 호출조차 되면 안 된다.
    evaluated: list[str] = []

    async def _fake_daily(code, period="D"):
        evaluated.append(code)
        return []  # insufficient_daily_history 로 reject — 호출 여부만 추적

    kis.get_daily_price = _fake_daily

    _, diagnostics = await scanner.scan_with_diagnostics(kis)

    assert diagnostics.rejection_counts.get("derivative_etf") == 3
    assert evaluated == ["005930"]


@pytest.mark.asyncio
async def test_plain_etf_still_passes_filter():
    """일반 ETF(순수 6자리·일반명)는 통과한다 — closing_price/daytrading 과 동일 기준."""
    scanner = BreakoutScanner()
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
