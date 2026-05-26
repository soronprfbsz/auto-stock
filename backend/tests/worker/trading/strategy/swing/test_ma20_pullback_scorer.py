"""Ma20PullbackScorer 단위 테스트.

진입 룰 (백테스트 2026-05-26 검증 — shadow_vpvr_strategies.entry_ma20_pullback):
  - |close - MA20(현재 봉 포함)| / MA20 <= 0.02
  - close > prev_close (전일 종가 대비 상승 = 반등)
  - volume >= vol_avg20(현재 봉 포함) * 1.3
가드:
  - 260일 lookback 저점 +3% 이내 진입 금지 (하락 추세 차단)
캔들 순서: 최신 → 과거 (candles[0] = 오늘)
"""

from app.worker.trading.strategy.swing.ma20_pullback_scorer import Ma20PullbackScorer


def _flat_candles(
    n: int,
    base_price: int = 50_000,
    base_volume: int = 1_000_000,
) -> list[dict]:
    """n개의 봉. 직전 20봉(MA20 윈도우)은 base_price 횡보, 그 이전은 깊은 저점
    (base_price × 0.7) — 52w_low 가드(현재가 ≤ 저점×1.03)를 자연스럽게 우회시킨다.
    n < 20이면 전부 base_price 횡보.
    """
    candles: list[dict] = []
    for _ in range(min(20, n)):
        candles.append(
            {
                "open": base_price,
                "high": base_price,
                "low": base_price,
                "close": base_price,
                "volume": base_volume,
            }
        )
    deep_low = max(1, int(base_price * 0.7))
    for _ in range(max(0, n - 20)):
        candles.append(
            {
                "open": deep_low,
                "high": deep_low,
                "low": deep_low,
                "close": deep_low,
                "volume": base_volume,
            }
        )
    return candles


def _set_today(
    candles: list[dict],
    *,
    close: int,
    volume: int,
    open_: int | None = None,
    high: int | None = None,
    low: int | None = None,
) -> list[dict]:
    """candles[0]만 덮어쓴 새 리스트."""
    new = [dict(c) for c in candles]
    new[0]["close"] = close
    new[0]["volume"] = volume
    new[0]["open"] = close if open_ is None else open_
    new[0]["high"] = max(close, new[0]["open"]) if high is None else high
    new[0]["low"] = min(close, new[0]["open"]) if low is None else low
    return new


def _valid_signal() -> list[dict]:
    """반등(50_000→50_300) + MA20 근접 + 거래량 1.5×."""
    base = _flat_candles(25, base_price=50_000, base_volume=1_000_000)
    return _set_today(base, close=50_300, volume=1_500_000)


# ── 기본 거부 케이스 ───────────────────────────────────────────────


class TestMa20PullbackScorerBasicReject:
    def test_too_few_candles_returns_none(self):
        result = Ma20PullbackScorer().score("005930", _flat_candles(10))
        assert result is None

    def test_invalid_current_price_returns_none(self):
        candles = _flat_candles(25)
        candles = _set_today(candles, close=0, volume=1_500_000)
        assert Ma20PullbackScorer().score("005930", candles) is None

    def test_far_above_ma20_returns_none(self):
        """MA20 +5% → 차단."""
        candles = _flat_candles(25, base_price=50_000)
        candles = _set_today(candles, close=52_500, volume=1_500_000)
        assert Ma20PullbackScorer().score("005930", candles) is None

    def test_far_below_ma20_returns_none(self):
        """MA20 -5% → 차단."""
        candles = _flat_candles(25, base_price=50_000)
        candles = _set_today(candles, close=47_500, volume=1_500_000)
        assert Ma20PullbackScorer().score("005930", candles) is None

    def test_no_rebound_returns_none(self):
        """close <= prev_close → 반등 X → 차단."""
        candles = _flat_candles(25, base_price=50_000)
        # close = prev_close (도지 — 반등 아님)
        candles = _set_today(candles, close=50_000, volume=1_500_000)
        assert Ma20PullbackScorer().score("005930", candles) is None

    def test_close_below_prev_returns_none(self):
        """close < prev_close → 차단."""
        candles = _flat_candles(25, base_price=50_000)
        candles = _set_today(candles, close=49_700, volume=1_500_000)
        assert Ma20PullbackScorer().score("005930", candles) is None

    def test_low_volume_returns_none(self):
        """거래량 1.2× (1.3× 미만) → 차단."""
        candles = _flat_candles(25, base_price=50_000, base_volume=1_000_000)
        candles = _set_today(candles, close=50_300, volume=1_200_000)
        assert Ma20PullbackScorer().score("005930", candles) is None

    def test_near_52w_low_returns_none(self):
        """260일 저점 +3% 이내 → 차단 (다른 조건 모두 OK여도)."""
        # 과거→현재 하락 추세 (candles는 최신→과거 순서이므로 인덱스 큰 쪽이 과거)
        candles = []
        for i in range(130):
            # i=129 (가장 과거) = 100_000, i=0 (현재) = 40_000
            price = int(40_000 + (100_000 - 40_000) * (i / 129))
            candles.append(
                {
                    "open": price,
                    "high": price,
                    "low": price,
                    "close": price,
                    "volume": 1_000_000,
                }
            )
        # 양봉(반등) + 거래량 충분히 부풀려도 52w low 가드에 막혀야 한다
        # prev_close = candles[1].close ≈ 40_465
        candles = _set_today(candles, close=41_000, volume=1_500_000)
        assert Ma20PullbackScorer().score("005930", candles) is None


# ── 정상 신호 ──────────────────────────────────────────────────────


class TestMa20PullbackScorerValidSignal:
    def test_valid_signal_returns_score(self):
        result = Ma20PullbackScorer().score("005930", _valid_signal())
        assert result is not None
        assert result.stock_code == "005930"
        assert result.current_price == 50_300
        assert result.prev_close == 50_000
        assert result.is_rebound is True
        assert 0.0 < result.momentum_score <= 100.0

    def test_ma20_diff_pct_positive_when_above(self):
        result = Ma20PullbackScorer().score("005930", _valid_signal())
        assert result is not None
        assert result.ma20_diff_pct > 0
        assert result.ma20_diff_pct <= 0.02

    def test_ma20_diff_pct_negative_when_below(self):
        candles = _flat_candles(25, base_price=50_000)
        # 어제(candles[1])는 49_500으로 두고, 오늘(candles[0])은 49_700 — 반등 + MA20 아래
        candles[1] = dict(candles[1], close=49_500, open=49_500, high=49_500, low=49_500)
        candles = _set_today(candles, close=49_700, volume=1_500_000)
        result = Ma20PullbackScorer().score("005930", candles)
        assert result is not None
        assert result.ma20_diff_pct < 0
        assert abs(result.ma20_diff_pct) <= 0.02

    def test_volume_ratio_matches_definition(self):
        """volume_ratio = current_volume / vol_avg20 (현재 봉 포함)."""
        result = Ma20PullbackScorer().score("005930", _valid_signal())
        assert result is not None
        # vol_avg20 = (1_500_000 + 1_000_000*19) / 20 = 1_025_000
        # ratio = 1_500_000 / 1_025_000 ≈ 1.463
        assert abs(result.volume_ratio - (1_500_000 / 1_025_000)) < 0.01

    def test_higher_volume_yields_higher_score(self):
        scorer = Ma20PullbackScorer()

        candles_low = _flat_candles(25, base_price=50_000)
        candles_low = _set_today(candles_low, close=50_300, volume=1_400_000)
        s_low = scorer.score("005930", candles_low)

        candles_high = _flat_candles(25, base_price=50_000)
        candles_high = _set_today(candles_high, close=50_300, volume=3_000_000)
        s_high = scorer.score("005930", candles_high)

        assert s_low is not None and s_high is not None
        assert s_high.momentum_score > s_low.momentum_score

    def test_closer_to_ma20_yields_higher_score(self):
        scorer = Ma20PullbackScorer()

        candles_near = _flat_candles(25, base_price=50_000)
        candles_near = _set_today(candles_near, close=50_100, volume=1_500_000)
        s_near = scorer.score("005930", candles_near)

        candles_far = _flat_candles(25, base_price=50_000)
        candles_far = _set_today(candles_far, close=50_700, volume=1_500_000)
        s_far = scorer.score("005930", candles_far)

        assert s_near is not None and s_far is not None
        assert s_near.momentum_score > s_far.momentum_score

    def test_detail_contains_key_fields(self):
        result = Ma20PullbackScorer().score("005930", _valid_signal())
        assert result is not None
        assert "MA20" in result.detail

    def test_score_breakdown_present(self):
        result = Ma20PullbackScorer().score("005930", _valid_signal())
        assert result is not None
        assert "ma20_proximity" in result.score_breakdown
        assert "volume_strength" in result.score_breakdown
        assert "rebound_strength" in result.score_breakdown
        assert "total" in result.score_breakdown
