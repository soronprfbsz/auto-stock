"""Stage 0 계측 — 스캔 유니버스 전수 스냅샷.

2026-07-31 다각도 분석의 결론에서 나온 계측이다. daytrading 퍼널에는 후보를 줄
세우는 랭킹 축이 **하나도 없고**(scan_detail.score 118,212행 전부 NULL), 후보에
저장되는 피처도 change_rate·volume_ratio 2개뿐이라 "무엇을 샀어야 했나"를 사후에
물을 수조차 없었다. 그런데 후보 풀 안에는 매 거래일 오르는 종목이 있었다
(61/61 거래일 일별 best 양수, 상위 10% +2~3%) — 유니버스가 아니라 선별 문제다.

그래서 게이트 통과 여부와 **무관하게** 순위 API 가 준 전 종목을 같은 스키마로
남긴다. 통과분만 기록하면 '이미 걸러진 것들끼리'만 비교하게 돼 횡단면 랭킹을
검증할 수 없기 때문. 로깅 전용이며 매매 판단에는 일절 관여하지 않는다.
"""

from datetime import datetime

import pytest

from app.external.kis.models import RankItem
from app.worker.trading.strategy.daytrading.scanner import DayTradingScanner
from app.worker.trading.strategy.daytrading.universe_snapshot import (
    SNAPSHOT_SCHEMA_VERSION,
    UniverseObservation,
    build_snapshot_context,
    minutes_since_open,
    round_number_gap_pct,
)

# 15:30 → 장 경과율 1.0 이라 RVOL 시간보정이 항등이 되어 기대값이 단순해진다.
_MARKET_CLOSE = datetime(2026, 7, 31, 15, 30)


def _rank_item(
    code: str,
    *,
    change_rate: float = 5.0,
    prev_volume: int = 1_000_000,
    volume: int = 3_000_000,
    name: str | None = None,
) -> RankItem:
    return RankItem(
        stock_code=code,
        stock_name=name or f"종목{code}",
        current_price=10_000,
        change_rate=change_rate,
        volume=volume,
        prev_volume=prev_volume,
    )


def _make_kis(items: list[RankItem], *, trading_value: int = 50_000_000_000, spread_ask: int = 10_010):
    from unittest.mock import AsyncMock, MagicMock

    kis = MagicMock()
    kis.get_change_rank = AsyncMock(return_value=items)
    kis.get_volume_rank = AsyncMock(return_value=[])
    price = MagicMock()
    price.current_price = 10_000
    price.trading_value = trading_value
    price.prev_volume_rate_pct = 300.0
    kis.get_price = AsyncMock(return_value=price)
    asking = MagicMock()
    asking.ask_prices = [spread_ask]
    asking.bid_prices = [10_000]
    kis.get_asking_price = AsyncMock(return_value=asking)
    return kis


class TestRoundNumberGap:
    """어림수 근접도 — KRX 실증(우민철·김명애 2025) 사후 검정용 피처.

    분모는 가격이 아니라 **그리드**다. 가격으로 나누면 값이 `그리드/가격`에 지배당해
    어림수 근접도가 아니라 가격 자릿수의 프록시가 된다(라이브 59종목 실측: 90원
    종목이 10.11, 29%가 0.5 초과) — 그러면 원 가설이 검정되지 않는다.
    """

    @pytest.mark.parametrize(
        "price,expected",
        [
            (4_475, (5_000 - 4_475) / 1_000),  # 1천원 그리드
            (9_850, (10_000 - 9_850) / 1_000),  # 1만원 목전
            (45_000, (50_000 - 45_000) / 10_000),  # 1만원 그리드
            (250_000, (300_000 - 250_000) / 100_000),  # 10만원 그리드
            (94, (100 - 94) / 10),  # 저가주 — 자릿수 그리드라 스케일 프리
        ],
    )
    def test_gap_to_next_level(self, price, expected):
        assert round_number_gap_pct(price) == pytest.approx(expected)

    @pytest.mark.parametrize("price", [90, 850, 4_475, 9_850, 45_000, 250_000, 1_000_000])
    def test_always_within_unit_interval(self, price):
        """[0,1) 을 벗어나면 횡단면 rank 가 가격대 순위로 오염된다."""
        gap = round_number_gap_pct(price)
        assert gap is not None
        assert 0.0 <= gap < 1.0

    def test_exactly_on_level_is_zero(self):
        # 어림수에 정확히 안착한 상태 = 이미 도달했으므로 거리 0.
        assert round_number_gap_pct(10_000) == 0.0

    def test_non_positive_price_is_unknown(self):
        # 0 을 반환하면 "어림수에 도달"이라는 가짜 신호가 된다 → 결측으로.
        assert round_number_gap_pct(0) is None


class TestMinutesSinceOpen:
    def test_counts_from_market_open(self):
        assert minutes_since_open(datetime(2026, 7, 31, 9, 30)) == 30

    def test_before_open_is_negative(self):
        # 장 전 스캔(동시호가)도 그대로 기록해 분석에서 걸러낼 수 있게 한다.
        assert minutes_since_open(datetime(2026, 7, 31, 8, 50)) == -10


class TestBuildSnapshotContext:
    def _obs(self, **kw) -> UniverseObservation:
        base = dict(
            stock_code="005930",
            stock_name="삼성전자",
            current_price=9_850,
            change_rate=0.041,
            universe="change_rank",
            universe_rank=3,
            gate="passed",
            volume_ratio=2.4,
            trading_value=80_000_000_000,
            spread_pct=0.001,
        )
        base.update(kw)
        return UniverseObservation(**base)

    def test_context_carries_full_feature_vector(self):
        ctx = build_snapshot_context(
            self._obs(),
            snapshot_min=30,
            kospi_change_rate=0.0072,
            disclosure_rcept_dt="20260731",
            disclosure_event_type="buyback",
        )

        assert ctx["v"] == SNAPSHOT_SCHEMA_VERSION
        assert ctx["gate"] == "passed"
        assert ctx["universe"] == "change_rank"
        assert ctx["universe_rank"] == 3
        assert ctx["change_rate"] == pytest.approx(0.041)
        assert ctx["volume_ratio"] == pytest.approx(2.4)
        assert ctx["trading_value"] == 80_000_000_000
        assert ctx["spread_pct"] == pytest.approx(0.001)
        assert ctx["snapshot_min"] == 30
        assert ctx["kospi_change_rate"] == pytest.approx(0.0072)
        assert ctx["round_gap_pct"] == pytest.approx((10_000 - 9_850) / 1_000)
        assert ctx["has_disclosure"] is True
        assert ctx["disclosure_rcept_dt"] == "20260731"
        assert ctx["disclosure_event_type"] == "buyback"

    def test_missing_values_stay_null_not_zero(self):
        """결측을 0 으로 채우면 지표 분석에 가짜 클러스터가 생긴다(volume_ratio 전례)."""
        ctx = build_snapshot_context(
            self._obs(volume_ratio=None, trading_value=None, spread_pct=None),
            snapshot_min=0,
            kospi_change_rate=None,
            disclosure_rcept_dt=None,
            disclosure_event_type=None,
        )

        assert ctx["volume_ratio"] is None
        assert ctx["trading_value"] is None
        assert ctx["spread_pct"] is None
        assert ctx["kospi_change_rate"] is None
        assert ctx["has_disclosure"] is False


class TestScannerUniverseSink:
    """스캐너가 게이트 판정과 무관하게 전 종목을 sink 에 남기는지."""

    @pytest.mark.asyncio
    async def test_records_passed_and_every_rejection_reason(self):
        scanner = DayTradingScanner()
        items = [
            _rank_item("000001"),  # 통과
            _rank_item("000002", change_rate=25.0),  # 등락률 상한 초과
            _rank_item("000003", prev_volume=100_000_000),  # RVOL 미달
        ]
        kis = _make_kis(items)
        sink: list[UniverseObservation] = []

        candidates, _, _ = await scanner.scan(kis, now=_MARKET_CLOSE, universe_sink=sink)

        assert [c.stock_code for c in candidates] == ["000001"]
        gates = {o.stock_code: o.gate for o in sink}
        assert gates == {
            "000001": "passed",
            "000002": "change_rate",
            "000003": "volume_ratio",
        }

    @pytest.mark.asyncio
    async def test_records_held_and_blocked_stocks(self):
        """보유·차단 종목도 남긴다 — 빠뜨리면 횡단면에 구멍이 생겨 IC 가 편향된다."""
        scanner = DayTradingScanner()
        kis = _make_kis([_rank_item("000001"), _rank_item("000002")])
        sink: list[UniverseObservation] = []

        await scanner.scan(
            kis,
            held_codes={"000001"},
            blocked_codes={"000002"},
            now=_MARKET_CLOSE,
            universe_sink=sink,
        )

        assert {o.stock_code: o.gate for o in sink} == {
            "000001": "already_held",
            "000002": "blocked",
        }

    @pytest.mark.asyncio
    async def test_preserves_universe_origin_and_rank(self):
        from unittest.mock import AsyncMock

        scanner = DayTradingScanner()
        kis = _make_kis([_rank_item("000001"), _rank_item("000002")])
        kis.get_volume_rank = AsyncMock(return_value=[_rank_item("000003")])
        sink: list[UniverseObservation] = []

        await scanner.scan(kis, now=_MARKET_CLOSE, universe_sink=sink)

        by_code = {o.stock_code: o for o in sink}
        assert by_code["000001"].universe == "change_rank"
        assert by_code["000001"].universe_rank == 1
        assert by_code["000002"].universe_rank == 2
        assert by_code["000003"].universe == "volume_rank"
        # 랭크는 유니버스별 순위 — 합집합 통짜 인덱스면 두 유니버스를 비교할 수 없다.
        assert by_code["000003"].universe_rank == 1

    @pytest.mark.asyncio
    async def test_sink_is_optional(self):
        """기존 호출부(테스트 포함)가 sink 없이 그대로 동작해야 한다."""
        scanner = DayTradingScanner()
        kis = _make_kis([_rank_item("000001")])

        candidates, _, _ = await scanner.scan(kis, now=_MARKET_CLOSE)

        assert [c.stock_code for c in candidates] == ["000001"]

    @pytest.mark.asyncio
    async def test_passed_observation_carries_priced_features(self):
        """통과 종목은 get_price/호가까지 갔으므로 거래대금·스프레드가 실려야 한다."""
        scanner = DayTradingScanner()
        kis = _make_kis([_rank_item("000001")], trading_value=71_000_000_000, spread_ask=10_020)
        sink: list[UniverseObservation] = []

        await scanner.scan(kis, now=_MARKET_CLOSE, universe_sink=sink)

        obs = sink[0]
        assert obs.trading_value == 71_000_000_000
        assert obs.spread_pct == pytest.approx(0.002)
        assert obs.volume_ratio == pytest.approx(3.0)

    @pytest.mark.asyncio
    async def test_early_rejected_observation_has_no_priced_features(self):
        """추가 API 호출 0 원칙 — 밴드에서 잘린 종목은 가격조회를 하지 않는다."""
        scanner = DayTradingScanner()
        kis = _make_kis([_rank_item("000002", change_rate=25.0)])
        sink: list[UniverseObservation] = []

        await scanner.scan(kis, now=_MARKET_CLOSE, universe_sink=sink)

        assert sink[0].trading_value is None
        assert sink[0].spread_pct is None
        kis.get_price.assert_not_awaited()
