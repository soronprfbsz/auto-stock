"""ClosingPriceScanner — 파생ETF/인버스/레버리지/ETN universe 제외 검증.

종가베팅(Dante Core) 후보는 KIS 순위분석 API(등락률+거래량 rank)를 직접 쓰는데,
순위 API는 파생ETF·ETN·인버스·레버리지를 걸러주지 않아 0167A0(SOL AI반도체TOP2,
레터코드)·243880(TIGER 200IT레버리지) 같은 종목이 종가베팅 후보로 유입됐다
(2026-06-18 분석: 진입 ETF 2건 0승). daytrading/scalping_vwap 과 동일한
DerivativeEtfFilter 를 universe 단계에서 적용해 제외한다.
"""

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.external.kis.models import RankItem
from app.worker.trading.strategy.closing_price.scanner import ClosingPriceScanner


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
    scanner = ClosingPriceScanner()
    items = [
        _rank_item("005930", "삼성전자"),  # 일반주 — universe 통과(이후 _evaluate)
        _rank_item("0167A0", "SOL AI반도체TOP2플러스"),  # 레터코드 ETF — 제외
        _rank_item("243880", "TIGER 200IT레버리지"),  # 레버리지 — 제외
        _rank_item("122630", "KODEX 레버리지"),  # 레버리지 — 제외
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

    candidates, diagnostics = await scanner.scan_with_diagnostics(kis)

    assert diagnostics.rejection_counts.get("derivative_etf") == 3
    assert "005930" in evaluated
    assert "0167A0" not in evaluated
    assert "243880" not in evaluated
    assert "122630" not in evaluated


@pytest.mark.asyncio
async def test_plain_etf_still_passes_filter():
    """일반 ETF(순수 6자리·일반명, 예 396500 TIGER 반도체TOP10)는 DerivativeEtfFilter 를
    통과한다(scalping/daytrading 의도 일치) — 종가베팅 전용 추가 배제는 별도 결정사항.
    이 테스트는 현재 동작을 못박아 회귀를 막는다."""
    scanner = ClosingPriceScanner()
    items = [_rank_item("396500", "TIGER 반도체TOP10")]
    kis = MagicMock()
    kis.get_change_rank = AsyncMock(return_value=items)
    kis.get_volume_rank = AsyncMock(return_value=[])
    evaluated: list[str] = []

    async def _fake_daily(code, period="D"):
        evaluated.append(code)
        return []

    kis.get_daily_price = _fake_daily

    _, diagnostics = await scanner.scan_with_diagnostics(kis)

    assert diagnostics.rejection_counts.get("derivative_etf", 0) == 0
    assert "396500" in evaluated
