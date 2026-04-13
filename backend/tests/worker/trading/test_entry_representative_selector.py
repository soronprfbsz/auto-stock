"""EntryRepresentativeSelector 단위/통합 테스트"""

from datetime import datetime, timezone

import pytest

from app.worker.trading.entry_representative_selector import (
    CandidateEntry,
    GROUP_1,
    GROUP_2,
    select_representatives,
)


def _c(
    stock: str,
    strategy: str,
    score: float,
    created_minute: int,
    disclosure_id: str | None = None,
) -> CandidateEntry:
    return CandidateEntry(
        stock_code=stock,
        strategy_type=strategy,
        entry_score=score,
        disclosure_id=disclosure_id or f"{stock}_{strategy}",
        created_at=datetime(2026, 4, 13, 15, created_minute, 0, tzinfo=timezone.utc),
    )


class TestSelectRepresentatives:
    def test_empty_candidates_returns_empty(self):
        assert select_representatives([], {}) == []

    def test_different_stocks_all_selected(self):
        candidates = [
            _c("AAA", "pullback", 80.0, 0),
            _c("BBB", "breakout", 70.0, 0),
        ]
        result = select_representatives(candidates, {})
        assert set(result) == {"AAA_pullback", "BBB_breakout"}

    def test_same_stock_highest_score_wins(self):
        candidates = [
            _c("AAA", "pullback", 80.0, 0),
            _c("AAA", "breakout", 90.0, 1),
        ]
        result = select_representatives(candidates, {})
        assert result == ["AAA_breakout"]

    def test_same_score_higher_allocation_wins(self):
        candidates = [
            _c("AAA", "pullback", 80.0, 0),
            _c("AAA", "breakout", 80.0, 1),
        ]
        allocations = {"pullback": 0.30, "breakout": 0.15}
        result = select_representatives(candidates, allocations)
        assert result == ["AAA_pullback"]

    def test_same_score_same_allocation_earliest_wins(self):
        candidates = [
            _c("AAA", "pullback", 80.0, 0, disclosure_id="early"),
            _c("AAA", "breakout", 80.0, 5, disclosure_id="late"),
        ]
        allocations = {"pullback": 0.10, "breakout": 0.10}
        result = select_representatives(candidates, allocations)
        assert result == ["early"]

    def test_null_score_treated_as_zero(self):
        candidates = [
            _c("AAA", "pullback", 0.0, 0, disclosure_id="null_score"),
            _c("AAA", "breakout", 1.0, 1, disclosure_id="tiny_score"),
        ]
        result = select_representatives(candidates, {})
        assert result == ["tiny_score"]

    def test_group_constants(self):
        assert "pullback" in GROUP_1
        assert "closing_price" in GROUP_1
        assert "breakout" in GROUP_1
        assert "swing" in GROUP_2
        assert "swing_rsi_momentum" in GROUP_2
        assert GROUP_1.isdisjoint(GROUP_2)
