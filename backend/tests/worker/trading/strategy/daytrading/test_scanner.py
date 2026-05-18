"""DayTradingScanner — RVOL-TOD(시간 보정 거래량 배율) 검증."""

from app.worker.trading.strategy.daytrading.scanner import _time_normalized_volume_ratio


class TestTimeNormalizedVolumeRatio:
    """RVOL-TOD 근사: 전일 종일거래량을 장 경과율로 스케일해 시간대를 보정한다.

    기존 `당일누적 / 전일종일`은 시간 보정이 없어 오전장에는 2.0 문턱을
    구조적으로 넘지 못했다. 경과율 정규화로 오전장에도 공정하게 측정된다.
    """

    def test_midday_scales_by_elapsed_fraction(self):
        # 11:00 = 장 시작(09:00) 후 120분 / 전체 390분 → 경과율 0.3077
        # today == prev 면 RVOL ≈ 1 / 0.3077 ≈ 3.25
        ratio = _time_normalized_volume_ratio(today_volume=1_000_000, prev_volume=1_000_000, now_min=11 * 60)
        assert round(ratio, 2) == 3.25

    def test_market_close_converges_to_raw_ratio(self):
        # 15:30 = 경과율 1.0 → 시간 보정 없는 원래 공식(당일/전일)과 수렴
        ratio = _time_normalized_volume_ratio(today_volume=2_000_000, prev_volume=1_000_000, now_min=15 * 60 + 30)
        assert ratio == 2.0

    def test_morning_is_not_structurally_blocked(self):
        # 09:30 = 경과 30분, 경과율 ≈ 0.077
        # 당일 거래량이 전일의 15%만 쌓여도 RVOL ≈ 1.95 — 2.0 문턱 근처까지 도달
        ratio = _time_normalized_volume_ratio(today_volume=150_000, prev_volume=1_000_000, now_min=9 * 60 + 30)
        assert ratio > 1.9

    def test_zero_prev_volume_returns_zero(self):
        assert _time_normalized_volume_ratio(today_volume=100_000, prev_volume=0, now_min=11 * 60) == 0.0

    def test_early_open_clamps_elapsed_fraction(self):
        # 09:00 정각 — elapsed=0. 하한으로 클램프되어 분모 0 폭발 없이 유한값 반환
        ratio = _time_normalized_volume_ratio(today_volume=10_000, prev_volume=1_000_000, now_min=9 * 60)
        assert ratio >= 0.0
