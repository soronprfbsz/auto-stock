"""candidate_producer 의 filter_candidates + produce_candidates 단위 테스트."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.external.kis.models import RankItem
from app.worker.trading.strategy.scalping_momentum.candidate_producer import (
    filter_candidates,
    produce_candidates,
)
from app.worker.trading.strategy.scalping_momentum.config import (
    DynamicFilterConfig,
    ScreenerConfig,
)


def _rank(code: str, *, change: float, vol_change: float, price: int = 10000, name: str = "종목") -> RankItem:
    return RankItem(
        stock_code=code,
        stock_name=f"{name}{code}",
        current_price=price,
        change_rate=change,
        volume=100_000,
        prev_volume=50_000,
        volume_change_rate=vol_change,
    )


def _default_config() -> ScreenerConfig:
    return ScreenerConfig(
        universe_size=10,
        dynamic_filter=DynamicFilterConfig(
            volume_ratio_min=2.5,  # → KIS pct 150
            price_vs_prev_close_min_pct=0.005,
            price_vs_prev_close_max_pct=0.05,
            sector_momentum_min_pct=None,
        ),
    )


def test_filter_passes_within_bounds():
    cfg = _default_config()
    items = [
        _rank("A", change=2.0, vol_change=200.0),  # +2% / 3배 → pass
        _rank("B", change=0.3, vol_change=300.0),  # +0.3% → 최소 미달
        _rank("C", change=6.0, vol_change=300.0),  # +6% → 상한 초과
        _rank("D", change=3.0, vol_change=120.0),  # 2.4배 → 거래량 미달
    ]
    result = filter_candidates(items, cfg)
    codes = [r.stock_code for r in result]
    assert "A" in codes
    assert "B" not in codes
    assert "C" not in codes
    assert "D" not in codes


def test_filter_deduplicates_by_stock_code():
    cfg = _default_config()
    dup = _rank("A", change=2.0, vol_change=200.0)
    items = [dup, dup, _rank("E", change=1.5, vol_change=180.0)]
    result = filter_candidates(items, cfg)
    assert [r.stock_code for r in result] == ["A", "E"]


def test_filter_respects_universe_size_cap():
    cfg = _default_config()
    cfg.universe_size = 2
    items = [_rank(f"T{i:03d}", change=2.0, vol_change=200.0) for i in range(5)]
    result = filter_candidates(items, cfg)
    assert len(result) == 2


def test_filter_empty_when_no_items():
    cfg = _default_config()
    assert filter_candidates([], cfg) == []


def test_filter_boundary_at_exact_thresholds():
    """정확히 경계값 (0.5%, 5%, 2.5배) 이면 통과."""
    cfg = _default_config()
    items = [
        _rank("MIN", change=0.5, vol_change=150.0),  # 정확히 최소
        _rank("MAX", change=5.0, vol_change=150.0),  # 정확히 최대
    ]
    result = filter_candidates(items, cfg)
    codes = {r.stock_code for r in result}
    assert codes == {"MIN", "MAX"}


@pytest.mark.asyncio
async def test_produce_candidates_calls_kis_and_publishes():
    db = MagicMock()
    db.add = MagicMock()
    db.commit = AsyncMock()
    db.rollback = AsyncMock()

    redis = MagicMock()
    redis.publish = AsyncMock()

    kis = MagicMock()
    kis.get_volume_rank = AsyncMock(return_value=[_rank("005930", change=2.5, vol_change=250.0)])
    kis.get_change_rank = AsyncMock(return_value=[_rank("000660", change=3.0, vol_change=200.0)])

    async def _fake_record_scan(*args, **kwargs):
        return MagicMock(id="scan-1")

    async def _fake_record_scan_detail(*args, **kwargs):
        return None

    async def _fake_ensure_registered(*args, **kwargs):
        return None

    import app.worker.trading.strategy.scalping_momentum.candidate_producer as mod

    orig_record_scan = mod.record_scan
    orig_record_detail = mod.record_scan_detail
    orig_ensure = mod.ensure_stock_registered
    mod.record_scan = _fake_record_scan
    mod.record_scan_detail = _fake_record_scan_detail
    mod.ensure_stock_registered = _fake_ensure_registered
    try:
        result = await produce_candidates(db, redis, kis, _default_config(), "mock")
    finally:
        mod.record_scan = orig_record_scan
        mod.record_scan_detail = orig_record_detail
        mod.ensure_stock_registered = orig_ensure

    assert result.total_checked == 2
    assert result.passed == 2
    assert set(result.codes) == {"005930", "000660"}
    redis.publish.assert_awaited_once()
    payload = json.loads(redis.publish.await_args.args[1])
    assert set(payload["codes"]) == {"005930", "000660"}
    assert payload["source"] == "scalping_momentum"


@pytest.mark.asyncio
async def test_produce_candidates_skips_publish_when_no_results():
    db = MagicMock()
    db.commit = AsyncMock()
    db.rollback = AsyncMock()

    redis = MagicMock()
    redis.publish = AsyncMock()

    kis = MagicMock()
    kis.get_volume_rank = AsyncMock(return_value=[])
    kis.get_change_rank = AsyncMock(return_value=[])

    result = await produce_candidates(db, redis, kis, _default_config(), "mock")
    assert result.passed == 0
    redis.publish.assert_not_awaited()


@pytest.mark.asyncio
async def test_produce_candidates_handles_api_failure():
    """한쪽 API 실패해도 다른 쪽 결과로 진행."""
    db = MagicMock()
    db.commit = AsyncMock()
    db.rollback = AsyncMock()

    redis = MagicMock()
    redis.publish = AsyncMock()

    kis = MagicMock()
    kis.get_volume_rank = AsyncMock(side_effect=Exception("API down"))
    kis.get_change_rank = AsyncMock(return_value=[_rank("005930", change=2.0, vol_change=200.0)])

    async def _ok(*args, **kwargs):
        return MagicMock(id="scan-1") if "record_scan" in _ok.__name__ else None

    import app.worker.trading.strategy.scalping_momentum.candidate_producer as mod

    mod.record_scan = AsyncMock(return_value=MagicMock(id="scan-1"))
    mod.record_scan_detail = AsyncMock()
    mod.ensure_stock_registered = AsyncMock()

    result = await produce_candidates(db, redis, kis, _default_config(), "mock")
    assert result.passed == 1
    assert result.codes == ["005930"]
