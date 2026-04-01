from app.external.kis.models import RankItem
from app.api.screener.filters.price_momentum import PriceMomentumFilter
from app.api.screener.filters.volume_spike import VolumeSpikeFilter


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
