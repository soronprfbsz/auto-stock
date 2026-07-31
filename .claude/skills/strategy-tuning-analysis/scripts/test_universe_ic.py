import datetime
import importlib.util
import pathlib
import sys

import pytest

spec = importlib.util.spec_from_file_location(
    "uic", pathlib.Path(__file__).with_name("universe_ic.py")
)
uic = importlib.util.module_from_spec(spec)
sys.modules["uic"] = uic
spec.loader.exec_module(uic)


def test_registered_features_match_snapshot_schema():
    """사전 등록 목록 밖의 피처를 여기서 늘리면 과적합이다 — 목록을 못박아 둔다."""
    keys = {k for k, _ in uic.FEATURES} | {k for k, _ in uic.BINARY_FEATURES}
    assert keys == {
        "change_rate",
        "volume_ratio",
        "volume",
        "trading_value",
        "spread_pct",
        "round_gap_pct",
        "universe_rank",
        "snapshot_min",
        "has_disclosure",
    }


class TestSpearman:
    def test_monotone_increasing_is_one(self):
        assert uic.spearman([1, 2, 3, 4, 5], [10, 20, 30, 40, 50]) == pytest.approx(1.0)

    def test_monotone_decreasing_is_minus_one(self):
        assert uic.spearman([1, 2, 3, 4, 5], [50, 40, 30, 20, 10]) == pytest.approx(-1.0)

    def test_ties_use_average_rank(self):
        assert uic.spearman([1, 1, 2, 2, 3], [5, 5, 3, 3, 1]) == pytest.approx(-1.0)

    def test_no_variance_is_undefined_not_zero(self):
        # 0 을 반환하면 "상관 없음"으로 읽혀 표본이 있는 것처럼 집계된다.
        assert uic.spearman([1, 1, 1], [1, 2, 3]) is None

    def test_too_few_points_is_undefined(self):
        assert uic.spearman([1, 2], [1, 2]) is None

    def test_rank_based_not_value_based(self):
        """단조 비선형이면 Pearson 은 1 이 아니지만 Spearman 은 1이어야 한다."""
        assert uic.spearman([1, 2, 3, 4], [1, 4, 9, 1000]) == pytest.approx(1.0)


class TestTStat:
    def test_consistent_signal_gives_large_t(self):
        _, _, t = uic.t_stat([0.10, 0.12, 0.09, 0.11, 0.10])
        assert t > 2

    def test_sign_flipping_noise_gives_small_t(self):
        _, _, t = uic.t_stat([0.10, -0.12, 0.09, -0.11, 0.10])
        assert abs(t) < 2

    def test_zero_variance_returns_zero_t(self):
        # 표본이 전부 같으면 sd=0 — 나눗셈 폭발 대신 t=0(판정 불가).
        mean, sd, t = uic.t_stat([0.1, 0.1, 0.1])
        assert mean == pytest.approx(0.1)
        assert (sd, t) == (0.0, 0.0)

    def test_single_sample_is_not_significant(self):
        _, _, t = uic.t_stat([0.5])
        assert t == 0.0


def test_iso_week_groups_by_calendar_week():
    mon = datetime.date(2026, 7, 27)
    fri = datetime.date(2026, 7, 31)
    nxt = datetime.date(2026, 8, 3)
    assert uic.iso_week(mon) == uic.iso_week(fri)
    assert uic.iso_week(nxt) != uic.iso_week(fri)


def test_query_only_reads_labeled_snapshot_rows():
    """라벨 없는 행이 섞이면 '아직 라벨 안 된 것'과 '라벨 불가'가 구분되지 않는다."""
    sql = uic.ROWS_SQL
    assert "phase = 'universe_snapshot'" in sql
    assert "context ? 'labels'" in sql
    assert "DISTINCT ON (d, stock_code)" in sql  # 장중 재시작 중복 제거
    assert "strategy_type = 'daytrading'" in sql
