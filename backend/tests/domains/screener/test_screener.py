import pytest

from app.domains.screener.filters.derivative_etf import DerivativeEtfFilter
from app.domains.screener.filters.price_momentum import PriceMomentumFilter
from app.domains.screener.filters.volume_spike import VolumeSpikeFilter
from app.domains.screener.services import StockScreener
from app.external.kis.models import RankItem


def _make_rank_item(**overrides):
    """Create a RankItem with sensible defaults."""
    defaults = dict(
        stock_code="005930",
        stock_name="삼성전자",
        current_price=72000,
        change_rate=2.5,
        volume=30000000,
        prev_volume=15000000,
        volume_change_rate=200.0,
    )
    defaults.update(overrides)
    return RankItem(**defaults)


def test_volume_spike_filter_passes_high_volume():
    f = VolumeSpikeFilter(min_volume_change_rate=100.0)
    assert f.passes(_make_rank_item(volume_change_rate=200.0)) is True


def test_volume_spike_filter_rejects_low_volume():
    f = VolumeSpikeFilter(min_volume_change_rate=100.0)
    assert f.passes(_make_rank_item(volume_change_rate=50.0)) is False


def test_momentum_filter_passes_valid():
    f = PriceMomentumFilter(min_change_rate=2.0, max_change_rate=15.0, max_price=500000)
    assert f.passes(_make_rank_item(change_rate=5.0, current_price=72000)) is True


def test_momentum_filter_rejects_too_expensive():
    f = PriceMomentumFilter(min_change_rate=2.0, max_change_rate=15.0, max_price=50000)
    assert f.passes(_make_rank_item(current_price=72000)) is False


def test_momentum_filter_rejects_too_high_change():
    f = PriceMomentumFilter(min_change_rate=2.0, max_change_rate=15.0, max_price=500000)
    assert f.passes(_make_rank_item(change_rate=20.0)) is False


def test_momentum_filter_rejects_too_low_change():
    f = PriceMomentumFilter(min_change_rate=2.0, max_change_rate=15.0, max_price=500000)
    assert f.passes(_make_rank_item(change_rate=1.0)) is False


def test_derivative_filter_keeps_plain_stock():
    f = DerivativeEtfFilter()
    assert f.passes(_make_rank_item(stock_code="005930", stock_name="삼성전자")) is True


def test_derivative_filter_keeps_plain_index_etf():
    f = DerivativeEtfFilter()
    assert f.passes(_make_rank_item(stock_code="069500", stock_name="KODEX 200")) is True


def test_derivative_filter_rejects_non_numeric_code():
    # ELW/ETN/신주인수권 등 — 0197X0 은 오늘 "파생ETF 거래 불가"로 주문 거부된 코드
    f = DerivativeEtfFilter()
    assert f.passes(_make_rank_item(stock_code="0197X0", stock_name="어떤 ETN")) is False


def test_derivative_filter_rejects_q_prefixed_code():
    f = DerivativeEtfFilter()
    assert f.passes(_make_rank_item(stock_code="Q530107", stock_name="뭔가")) is False


def test_derivative_filter_rejects_leverage_name():
    f = DerivativeEtfFilter()
    assert f.passes(_make_rank_item(stock_code="122630", stock_name="KODEX 레버리지")) is False


def test_derivative_filter_rejects_inverse_futures_name():
    # 252670 — 순수 숫자 코드지만 파생ETF (선물/인버스/2X)
    f = DerivativeEtfFilter()
    assert f.passes(_make_rank_item(stock_code="252670", stock_name="KODEX 200선물인버스2X")) is False


def test_derivative_filter_rejects_etn_name():
    f = DerivativeEtfFilter()
    assert f.passes(_make_rank_item(stock_code="530031", stock_name="삼성 레버리지 원유선물 ETN")) is False


class FakeKis:
    def __init__(self, trading_value=500_000_000, ask=1005, bid=1000, change_rate=2.5, volume_change_rate=200.0):
        self._trading_value = trading_value
        self._ask = ask
        self._bid = bid
        self._change_rate = change_rate
        self._volume_change_rate = volume_change_rate
        self.price_calls = 0
        self.asking_calls = 0

    async def get_volume_rank(self):
        return [
            _make_rank_item(
                stock_code="005930",
                current_price=1000,
                change_rate=self._change_rate,
                volume_change_rate=self._volume_change_rate,
            )
        ]

    async def get_change_rank(self):
        return []

    async def get_price(self, stock_code: str):
        self.price_calls += 1
        return type("Price", (), {"trading_value": self._trading_value})()

    async def get_asking_price(self, stock_code: str):
        self.asking_calls += 1
        return type("Asking", (), {"ask_prices": [self._ask], "bid_prices": [self._bid]})()


@pytest.mark.asyncio
async def test_screener_filters_low_trading_value():
    screener = StockScreener(FakeKis(trading_value=100_000_000), {"min_trading_value": 300_000_000})

    items = await screener.screen_once()

    assert items == []


@pytest.mark.asyncio
async def test_screener_filters_wide_spread():
    screener = StockScreener(FakeKis(trading_value=500_000_000, ask=1030, bid=1000), {"max_spread_pct": 0.015})

    items = await screener.screen_once()

    assert items == []


@pytest.mark.asyncio
async def test_screener_keeps_liquid_tight_spread_candidate():
    screener = StockScreener(
        FakeKis(trading_value=500_000_000, ask=1010, bid=1000),
        {"min_trading_value": 300_000_000, "max_spread_pct": 0.015},
    )

    items = await screener.screen_once()

    assert len(items) == 1


@pytest.mark.asyncio
async def test_screener_keeps_good_smallcap_momentum_exception():
    screener = StockScreener(
        FakeKis(trading_value=120_000_000, ask=1020, bid=1000, change_rate=6.0, volume_change_rate=220.0),
        {
            "min_trading_value": 300_000_000,
            "max_spread_pct": 0.015,
            "momentum_exception_min_trading_value": 100_000_000,
            "momentum_exception_max_spread_pct": 0.025,
            "momentum_exception_min_change_rate": 3.0,
            "momentum_exception_max_change_rate": 12.0,
            "momentum_exception_min_volume_change_rate": 150.0,
        },
    )

    items = await screener.screen_once()

    assert len(items) == 1


@pytest.mark.asyncio
async def test_screener_rejects_weak_smallcap_even_with_exception_enabled():
    screener = StockScreener(
        FakeKis(trading_value=120_000_000, ask=1020, bid=1000, change_rate=1.8, volume_change_rate=120.0),
        {
            "min_trading_value": 300_000_000,
            "max_spread_pct": 0.015,
            "momentum_exception_min_trading_value": 100_000_000,
            "momentum_exception_max_spread_pct": 0.025,
            "momentum_exception_min_change_rate": 3.0,
            "momentum_exception_max_change_rate": 12.0,
            "momentum_exception_min_volume_change_rate": 150.0,
        },
    )

    items = await screener.screen_once()

    assert items == []


@pytest.mark.asyncio
async def test_screener_uses_quality_cache_between_runs():
    kis = FakeKis(trading_value=500_000_000, ask=1010, bid=1000)
    screener = StockScreener(
        kis,
        {
            "min_trading_value": 300_000_000,
            "max_spread_pct": 0.015,
            "quality_cache_ttl_sec": 180,
        },
    )

    first_items = await screener.screen_once()
    second_items = await screener.screen_once()

    assert len(first_items) == 1
    assert len(second_items) == 1
    assert kis.price_calls == 1
    assert kis.asking_calls == 1


class FailingQualityKis(FakeKis):
    async def get_price(self, stock_code: str):
        self.price_calls += 1
        raise RuntimeError("temporary failure")


class AlternateRankKis(FakeKis):
    async def get_volume_rank(self):
        return [_make_rank_item(stock_code="000660", stock_name="SK하이닉스", current_price=1000)]


@pytest.mark.asyncio
async def test_screener_preserves_previous_candidates_on_temporary_quality_failures():
    screener = StockScreener(FakeKis(trading_value=500_000_000, ask=1010, bid=1000))
    initial = await screener.screen_once()

    screener._kis = FailingQualityKis()
    preserved = await screener.screen_once()

    assert len(initial) == 1
    assert preserved == initial


class DerivativeRankKis(FakeKis):
    async def get_volume_rank(self):
        return [_make_rank_item(stock_code="0197X0", stock_name="어떤 ETN", current_price=1000)]


@pytest.mark.asyncio
async def test_screener_excludes_derivative_etf_before_quality_check():
    screener = StockScreener(DerivativeRankKis(trading_value=500_000_000, ask=1010, bid=1000))

    items = await screener.screen_once()

    assert items == []


@pytest.mark.asyncio
async def test_screener_retains_recent_candidates_to_reduce_subscription_churn():
    first_kis = FakeKis(trading_value=500_000_000, ask=1010, bid=1000)
    screener = StockScreener(
        first_kis,
        {
            "quality_check_limit": 4,
            "candidate_retention_sec": 300,
            "max_candidates": 5,
        },
    )
    initial = await screener.screen_once()

    second_kis = AlternateRankKis(trading_value=500_000_000, ask=1010, bid=1000)
    screener._kis = second_kis

    merged = await screener.screen_once()

    assert {item.stock_code for item in merged} == {"005930", "000660"}
