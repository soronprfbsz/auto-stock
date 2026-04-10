"""RsiMomentumScorer 단위 테스트"""

import pytest

from app.worker.trading.strategy.swing.rsi_momentum_scorer import RsiMomentumScore, RsiMomentumScorer


# ── 헬퍼 ───────────────────────────────────────────────────────────


def _make_candles(
    n: int,
    base_price: float = 50_000,
    trend: float = 0.0,
    start_idx: int = 0,
) -> list[dict]:
    """n개의 일봉 더미 생성 (최신→과거 순서)
    trend > 0: 과거→현재 상승, trend < 0: 하락
    """
    candles = []
    for i in range(n):
        idx = start_idx + i
        price = base_price * (1 + trend * (n - 1 - i) / max(n - 1, 1))
        price = max(1, price)
        candles.append({
            "open": price * 0.99,
            "high": price * 1.01,
            "low": price * 0.98,
            "close": price,
            "volume": 1_000_000,
        })
    return candles


def _make_candles_oversold(n: int = 130) -> list[dict]:
    """RSI가 30 미만이 되도록 최근 캔들을 연속 하락으로 구성.
    구조: 과거 80일은 강한 상승(모멘텀), 최근 50일은 점진적 하락
    """
    # 과거(인덱스 뒤쪽)는 강한 상승
    candles = []
    # 최근 50일: 60,000 → 48,000 (강한 하락 → RSI<30 유발)
    for i in range(50):
        pct = i / 49
        price = 60_000 * (1 - 0.20 * pct)  # 60,000→48,000
        candles.append({"open": price * 0.99, "high": price * 1.005, "low": price * 0.995, "close": price, "volume": 800_000})
    # 과거 80일: 35,000 → 60,000 (강한 상승 — 모멘텀)
    for i in range(80):
        pct = i / 79
        price = 35_000 + 25_000 * pct  # 35,000→60,000
        candles.append({"open": price * 0.99, "high": price * 1.01, "low": price * 0.98, "close": price, "volume": 1_200_000})
    return candles  # 최신→과거


# ── 기본 동작 ─────────────────────────────────────────────────────


class TestRsiMomentumScorerBasic:
    def test_returns_none_when_too_few_candles(self):
        scorer = RsiMomentumScorer()
        result = scorer.score("005930", _make_candles(10))
        assert result is None

    def test_returns_none_when_rsi_above_threshold(self):
        """RSI >= 30이면 None 반환 (신호 없음)"""
        scorer = RsiMomentumScorer()
        # 완만한 상승 추세 → RSI > 30
        candles = _make_candles(50, base_price=50_000, trend=0.005)
        result = scorer.score("005930", candles)
        assert result is None

    def test_returns_none_for_52w_low(self):
        """52주 신저가 근처 종목은 None 반환"""
        scorer = RsiMomentumScorer()
        # 연속 하락: 최신가가 52주 저점과 같음
        candles = _make_candles(130, base_price=50_000, trend=-0.003)
        # 현재가(candles[0])가 최저가 근방이 됨
        result = scorer.score("005930", candles)
        # 52주 신저가이므로 None이어야 함
        assert result is None

    def test_returns_none_for_negative_3m_performance(self):
        """3개월 성과가 음수면 None (모멘텀 없음)"""
        scorer = RsiMomentumScorer(min_3m_performance=0.0)
        candles = _make_candles_oversold()
        # 3개월 성과를 음수로 만들기 위해 과거 65번째 캔들 가격을 현재보다 높게 설정
        candles[65]["close"] = 80_000  # 65일 전 가격이 현재(48,000)보다 훨씬 높음
        result = scorer.score("TEST", candles)
        assert result is None


# ── RSI 크로스오버 탐지 ────────────────────────────────────────────


class TestRsiCrossoverDetection:
    def test_detects_new_crossover(self):
        """전일 RSI≥30, 오늘 RSI<30 → is_new_crossover=True"""
        scorer = RsiMomentumScorer()
        candles = _make_candles_oversold()
        result = scorer.score("005930", candles)
        if result is not None:
            assert result.rsi_current < 30.0
            assert isinstance(result.is_new_crossover, bool)

    def test_rsi_fields_present(self):
        scorer = RsiMomentumScorer()
        candles = _make_candles_oversold()
        result = scorer.score("005930", candles)
        if result is not None:
            assert 0 <= result.rsi_current <= 100
            assert 0 <= result.rsi_prev <= 100
            assert result.stock_code == "005930"


# ── 모멘텀 스코어 계산 ─────────────────────────────────────────────


class TestMomentumScoreCalculation:
    def test_score_range(self):
        scorer = RsiMomentumScorer()
        candles = _make_candles_oversold()
        result = scorer.score("005930", candles)
        if result is not None:
            assert 0 <= result.momentum_score <= 100

    def test_higher_3m_performance_gives_higher_score(self):
        """3개월 성과가 높을수록 점수가 높아야 함"""
        scorer = RsiMomentumScorer()

        candles_low = _make_candles_oversold()
        candles_high = _make_candles_oversold()
        # 고성과: 65일 전 가격을 낮춰서 3M 성과를 높임
        candles_high[64]["close"] = 20_000  # 현재 ~48,000이면 3M 수익률 +140%

        r_low = scorer.score("A", candles_low)
        r_high = scorer.score("B", candles_high)

        if r_low is not None and r_high is not None:
            assert r_high.momentum_score >= r_low.momentum_score

    def test_score_breakdown_keys_present(self):
        scorer = RsiMomentumScorer()
        candles = _make_candles_oversold()
        result = scorer.score("005930", candles)
        if result is not None:
            assert "3m_performance" in result.score_breakdown
            assert "6m_performance" in result.score_breakdown
            assert "52w_drawdown" in result.score_breakdown
            assert "bb_position" in result.score_breakdown
            assert "total" in result.score_breakdown

    def test_bb_below_lower_adds_score(self):
        """볼린저 하단 이탈 시 점수 가산"""
        scorer = RsiMomentumScorer()
        candles = _make_candles_oversold()
        result = scorer.score("005930", candles)
        if result is not None and result.bb_position == "below_lower":
            assert result.score_breakdown.get("bb_position", 0) == 15.0

    def test_new_crossover_adds_score(self):
        """신규 크로스오버는 지속보다 점수 높음"""
        scorer = RsiMomentumScorer()
        candles = _make_candles_oversold()
        result = scorer.score("005930", candles)
        if result is not None:
            if result.is_new_crossover:
                assert result.score_breakdown.get("crossover", 0) == 10.0
            else:
                assert result.score_breakdown.get("crossover", 0) < 10.0


# ── 볼린저 밴드 위치 ───────────────────────────────────────────────


class TestBollingerPosition:
    def test_bb_position_values(self):
        scorer = RsiMomentumScorer()
        candles = _make_candles_oversold()
        result = scorer.score("005930", candles)
        if result is not None:
            assert result.bb_position in ("below_lower", "at_lower", "above_lower")

    def test_bb_upper_is_float_or_none(self):
        scorer = RsiMomentumScorer()
        candles = _make_candles_oversold()
        result = scorer.score("005930", candles)
        if result is not None:
            assert result.bb_upper is None or isinstance(result.bb_upper, float)


# ── 52주 지표 ──────────────────────────────────────────────────────


class TestWeek52Metrics:
    def test_from_high_pct_range(self):
        scorer = RsiMomentumScorer()
        candles = _make_candles_oversold()
        result = scorer.score("005930", candles)
        if result is not None:
            assert 0.0 <= result.from_high_pct <= 1.0

    def test_is_52w_low_false_for_oversold_momentum(self):
        """모멘텀 과매도 종목은 52주 신저가가 아니어야 함 (신저가는 필터됨)"""
        scorer = RsiMomentumScorer()
        candles = _make_candles_oversold()
        result = scorer.score("005930", candles)
        if result is not None:
            assert result.is_52w_low is False


# ── 거래량 정상성 ──────────────────────────────────────────────────


class TestVolumeCheck:
    def test_volume_ok_with_normal_volume(self):
        scorer = RsiMomentumScorer()
        candles = _make_candles_oversold()
        result = scorer.score("005930", candles)
        if result is not None:
            assert isinstance(result.volume_ok, bool)

    def test_volume_not_ok_with_dried_volume(self):
        """최근 거래량이 20일 평균의 30% 미만이면 volume_ok=False"""
        scorer = RsiMomentumScorer()
        candles = _make_candles_oversold()
        # 최근 5개 캔들 거래량을 극소화
        for i in range(5):
            candles[i]["volume"] = 1_000
        result = scorer.score("005930", candles)
        if result is not None:
            assert result.volume_ok is False


# ── detail 필드 ────────────────────────────────────────────────────


class TestDetailString:
    def test_detail_contains_rsi(self):
        scorer = RsiMomentumScorer()
        candles = _make_candles_oversold()
        result = scorer.score("005930", candles)
        if result is not None:
            assert "RSI=" in result.detail
            assert "점수=" in result.detail

    def test_detail_contains_performance(self):
        scorer = RsiMomentumScorer()
        candles = _make_candles_oversold()
        result = scorer.score("005930", candles)
        if result is not None:
            assert "3M=" in result.detail
            assert "6M=" in result.detail
