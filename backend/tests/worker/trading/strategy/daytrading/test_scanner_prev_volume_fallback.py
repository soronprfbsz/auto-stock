"""DayTradingScanner — 전일 거래량 미제공 종목이 통째로 탈락하던 버그 검증.

2026-07-30 발견. KIS 등락률순위 API(FHPST01700000)는 응답에 `prdy_vol` 필드가
**아예 없다**(원시 키 24개 실측, 30/30이 0). 거래량순위(FHPST01710000)만 준다.
그런데 스캐너가 `prev_volume <= 0`을 "거래량 조건 미달"로 세고 skip 해 왔기 때문에
**등락률순위에서 온 급등주 30종목이 매 스캔 전량 자동 탈락**했다. 그 결과 daytrading
후보는 역사적으로 100% 거래량순위 top30 출신이었고, ORB 모멘텀 전략이 설계상
겨냥한 급등주 유니버스를 한 번도 보지 못했다.

fix: "데이터 없음"과 "조건 미달"을 분리한다.
  1) prev_volume 이 있으면 기존 RVOL-TOD 경로 그대로(회귀 금지).
  2) 없으면 inquire-price 의 `prdy_vrss_vol_rate`(당일누적/전일종일 ×100)로 판정.
  3) 그것도 없으면 미달로 단정하지 않고 통과시키되 `volume_unverified` 로 계측.
"""

from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.external.kis.models import RankItem
from app.worker.trading.strategy.daytrading.scanner import (
    DayTradingScanner,
    _time_normalized_ratio_from_pct,
    _time_normalized_volume_ratio,
)

# 15:30 → 장 경과율 1.0 이라 시간 보정이 항등이 되어 기대값 계산이 단순해진다.
_MARKET_CLOSE = datetime(2026, 7, 30, 15, 30)


def _rank_item(code: str, *, prev_volume: int, volume: int = 3_000_000) -> RankItem:
    """change_rate 5% → 밴드[2%,10%] 통과. prev_volume 만 케이스별로 바꾼다."""
    return RankItem(
        stock_code=code,
        stock_name=f"종목{code}",
        current_price=10_000,
        change_rate=5.0,
        volume=volume,
        prev_volume=prev_volume,
    )


def _make_kis(items: list[RankItem], *, prev_volume_rate_pct: float) -> MagicMock:
    kis = MagicMock()
    kis.get_change_rank = AsyncMock(return_value=items)
    kis.get_volume_rank = AsyncMock(return_value=[])
    price = MagicMock()
    price.current_price = 10_000
    price.trading_value = 50_000_000_000  # ≥ min_trading_value 기본 30B
    price.prev_volume_rate_pct = prev_volume_rate_pct
    kis.get_price = AsyncMock(return_value=price)
    asking = MagicMock()
    asking.ask_prices = [10_010]
    asking.bid_prices = [10_000]  # spread 0.1% ≤ 1%
    kis.get_asking_price = AsyncMock(return_value=asking)
    return kis


class TestRatioFromPct:
    """`prdy_vrss_vol_rate`(%) 경로가 기존 RVOL-TOD 와 같은 척도여야 한다."""

    def test_matches_prev_volume_path_for_equivalent_input(self):
        # 당일 300만 / 전일 100만 = 300% → 두 경로가 같은 값을 내야 척도가 호환된다.
        from_volumes = _time_normalized_volume_ratio(3_000_000, 1_000_000, 11 * 60)
        from_pct = _time_normalized_ratio_from_pct(300.0, 11 * 60)
        assert round(from_volumes, 6) == round(from_pct, 6)

    def test_zero_pct_means_unavailable_not_zero_volume(self):
        # KIS 가 0.00 을 주는 경우가 있다(오늘 14종목 중 1건). 0 을 반환해
        # 호출부가 "판정 불가"로 분기할 수 있게 한다.
        assert _time_normalized_ratio_from_pct(0.0, 11 * 60) == 0.0


class TestPrevVolumeMissingFallback:
    @pytest.mark.asyncio
    async def test_change_rank_stock_without_prev_volume_becomes_candidate(self):
        """★버그 본체: prev_volume=0 이어도 실제 거래량이 충분하면 후보가 돼야 한다."""
        scanner = DayTradingScanner()
        kis = _make_kis([_rank_item("214330", prev_volume=0)], prev_volume_rate_pct=300.0)

        candidates, rejections, _ = await scanner.scan(kis, now=_MARKET_CLOSE)

        assert [c.stock_code for c in candidates] == ["214330"]
        assert rejections["volume_ratio"] == 0
        assert candidates[0].volume_ratio == pytest.approx(3.0)

    @pytest.mark.asyncio
    async def test_fallback_still_rejects_genuinely_low_volume(self):
        """완화가 아니다 — 대체 지표로 봐도 미달이면 그대로 거부한다."""
        scanner = DayTradingScanner()
        kis = _make_kis([_rank_item("290660", prev_volume=0)], prev_volume_rate_pct=120.0)

        candidates, rejections, _ = await scanner.scan(kis, now=_MARKET_CLOSE)

        assert candidates == []
        assert rejections["volume_ratio"] == 1
        assert rejections["volume_unverified"] == 0

    @pytest.mark.asyncio
    async def test_both_sources_missing_passes_as_unverified(self):
        """두 소스 모두 전일 거래량을 안 주면 '미달'로 단정하지 않고 통과·계측한다."""
        scanner = DayTradingScanner()
        kis = _make_kis([_rank_item("002210", prev_volume=0)], prev_volume_rate_pct=0.0)

        candidates, rejections, _ = await scanner.scan(kis, now=_MARKET_CLOSE)

        assert [c.stock_code for c in candidates] == ["002210"]
        assert rejections["volume_unverified"] == 1
        assert rejections["volume_ratio"] == 0
        # 판정 불가를 0.0 으로 기록하면 tercile 분석에 가짜 클러스터가 생긴다 → None.
        assert candidates[0].volume_ratio is None

    @pytest.mark.asyncio
    async def test_unverified_stock_still_subject_to_trading_value_floor(self):
        """유동성 안전판은 유지 — 판정 불가라고 거래대금 하한까지 면제하지 않는다."""
        scanner = DayTradingScanner({"min_trading_value": 5_000_000_000})
        kis = _make_kis([_rank_item("009730", prev_volume=0)], prev_volume_rate_pct=0.0)
        kis.get_price.return_value.trading_value = 100_000_000  # 1억 ≪ 50억

        candidates, rejections, _ = await scanner.scan(kis, now=_MARKET_CLOSE)

        assert candidates == []
        assert rejections["trading_value"] == 1


class TestUniverseOrigin:
    """후보 출처 기록 — 유니버스 복원 효과를 손익으로 검증하려면 필수."""

    @pytest.mark.asyncio
    async def test_change_rank_and_volume_rank_are_distinguishable(self):
        scanner = DayTradingScanner()
        kis = _make_kis([_rank_item("214330", prev_volume=0)], prev_volume_rate_pct=300.0)
        kis.get_volume_rank = AsyncMock(return_value=[_rank_item("005930", prev_volume=1_000_000)])

        candidates, _, _ = await scanner.scan(kis, now=_MARKET_CLOSE)

        origins = {c.stock_code: c.universe for c in candidates}
        assert origins == {"214330": "change_rank", "005930": "volume_rank"}

    @pytest.mark.asyncio
    async def test_duplicate_stock_is_attributed_to_change_rank(self):
        """양쪽에 다 있으면 등락률순위 레코드가 채택된다 — 그 레코드가 prev_volume=0 이라
        기존에는 급등+대량 종목(가장 좋은 후보)이 오히려 죽었다."""
        scanner = DayTradingScanner()
        kis = _make_kis([_rank_item("073240", prev_volume=0)], prev_volume_rate_pct=300.0)
        kis.get_volume_rank = AsyncMock(return_value=[_rank_item("073240", prev_volume=1_000_000)])

        candidates, _, _ = await scanner.scan(kis, now=_MARKET_CLOSE)

        assert [(c.stock_code, c.universe) for c in candidates] == [("073240", "change_rank")]


class TestNoRegressionOnVolumeRankPath:
    """거래량순위 출신(prev_volume 정상)은 기존 동작이 그대로여야 한다."""

    @pytest.mark.asyncio
    async def test_prev_volume_present_uses_existing_path(self):
        scanner = DayTradingScanner()
        kis = _make_kis(
            [_rank_item("005930", prev_volume=1_000_000, volume=3_000_000)],
            prev_volume_rate_pct=0.0,  # 쓰이면 안 되는 값 — 쓰이면 판정불가로 새어나간다
        )

        candidates, rejections, _ = await scanner.scan(kis, now=_MARKET_CLOSE)

        assert [c.stock_code for c in candidates] == ["005930"]
        assert candidates[0].volume_ratio == pytest.approx(3.0)
        assert rejections["volume_unverified"] == 0

    @pytest.mark.asyncio
    async def test_prev_volume_present_but_low_is_rejected_before_price_call(self):
        """미달이면 get_price 호출 전에 잘라 API 낭비를 막는 기존 최적화 유지."""
        scanner = DayTradingScanner()
        kis = _make_kis(
            [_rank_item("003280", prev_volume=1_000_000, volume=1_000_000)],
            prev_volume_rate_pct=999.0,
        )

        candidates, rejections, _ = await scanner.scan(kis, now=_MARKET_CLOSE)

        assert candidates == []
        assert rejections["volume_ratio"] == 1
        kis.get_price.assert_not_awaited()
