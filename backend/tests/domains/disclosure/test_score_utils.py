from app.domains.disclosure.score_utils import normalize_score_100, normalize_threshold_100


def test_normalize_score_100_prefers_entry_score() -> None:
    assert normalize_score_100(18, 82) == 82


def test_normalize_score_100_converts_30_scale_ai_score() -> None:
    assert normalize_score_100(15, None) == 50


def test_normalize_score_100_clamps_large_score() -> None:
    assert normalize_score_100(121, None) == 100


def test_normalize_threshold_100_supports_legacy_30_scale() -> None:
    assert normalize_threshold_100(15) == 50


def test_normalize_threshold_100_keeps_100_scale() -> None:
    assert normalize_threshold_100(60) == 60
