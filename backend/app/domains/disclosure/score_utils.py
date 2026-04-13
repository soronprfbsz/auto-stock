"""공시/후보 점수 정규화 유틸리티."""


def clamp_score_100(score: float | int | None) -> float | None:
    if score is None:
        return None
    return max(0.0, min(100.0, float(score)))


def normalize_30_to_100(score: float | int | None) -> float | None:
    if score is None:
        return None
    return clamp_score_100(float(score) / 30 * 100)


def normalize_score_100(
    ai_score: float | int | None,
    entry_score: float | int | None = None,
) -> float | None:
    if entry_score is not None:
        return clamp_score_100(entry_score)
    if ai_score is None:
        return None
    if float(ai_score) <= 30:
        return normalize_30_to_100(ai_score)
    return clamp_score_100(ai_score)


def normalize_threshold_100(score_threshold: float | int | None, default: float = 50.0) -> float:
    if score_threshold is None:
        return default
    value = float(score_threshold)
    if value <= 30:
        normalized = normalize_30_to_100(value)
        return normalized if normalized is not None else default
    return clamp_score_100(value) or default
