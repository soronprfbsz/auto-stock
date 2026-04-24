"""상한가 근접 판정 유틸 테스트.

한국 KOSPI/KOSDAQ 일일 ±30% 제한. 당일매수-당일매도 전략이 상한가
부근에서 매수하면 추가 상승 여력이 사라져 기대값이 음수가 된다.
"""

from app.common.market.upper_limit import is_near_upper_limit


class TestIsNearUpperLimit:
    def test_below_threshold_is_not_near_limit(self):
        # prev_close=10000, current=12000 → +20%, threshold 25% → 미접근
        assert is_near_upper_limit(12000, 10000, threshold_pct=0.25) is False

    def test_at_threshold_is_near_limit(self):
        # prev_close=10000, current=12500 → +25% 정확히 → 경계 포함 (접근으로 판정)
        assert is_near_upper_limit(12500, 10000, threshold_pct=0.25) is True

    def test_above_threshold_is_near_limit(self):
        # prev_close=10000, current=12600 → +26% → 접근
        assert is_near_upper_limit(12600, 10000, threshold_pct=0.25) is True

    def test_at_upper_limit_is_near_limit(self):
        # prev_close=10000, current=13000 → +30% 상한가 → 접근
        assert is_near_upper_limit(13000, 10000, threshold_pct=0.25) is True

    def test_below_zero_prev_close_returns_false(self):
        # prev_close 없거나 0 이하면 판정 불가 → 보수적으로 False (진입 차단 안 함)
        assert is_near_upper_limit(12500, 0, threshold_pct=0.25) is False
        assert is_near_upper_limit(12500, -1, threshold_pct=0.25) is False

    def test_negative_change_is_not_near_limit(self):
        # 하락 중인 종목은 상한가와 무관
        assert is_near_upper_limit(9000, 10000, threshold_pct=0.25) is False

    def test_custom_threshold_10pct(self):
        # 더 보수적인 10% 임계값
        assert is_near_upper_limit(11000, 10000, threshold_pct=0.10) is True
        assert is_near_upper_limit(10900, 10000, threshold_pct=0.10) is False

    def test_goyoung_case_reproduction(self):
        """2026-04-24 고영(098460) 실제 케이스: prev_close ~32500, 매수가 42300.

        당시 change_pct = (42300-32500)/32500 = +30.15% → 상한가 체결.
        기본 25% 임계에서는 당연히 차단되어야 한다.
        """
        prev_close = 32500
        buy_price = 42300
        assert is_near_upper_limit(buy_price, prev_close, threshold_pct=0.25) is True
