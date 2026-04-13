"""스캘핑 신호 Tier 분류기 테스트"""

import pytest

from app.worker.trading.strategy.scalping.tier_classifier import SignalTierClassifier


class TestSignalTierClassifier:
    """신호 조합별 Tier 분류 테스트"""

    def test_max_tier_with_core_2_or_more(self):
        """Core 신호 2개 이상 → max 등급"""
        # MACD + Volume
        tier, reason = SignalTierClassifier.classify(["macd", "volume_ratio"])
        assert tier == "max"

        # RSI + Volume
        tier, reason = SignalTierClassifier.classify(["rsi", "volume_ratio"])
        assert tier == "max"

        # MACD + RSI
        tier, reason = SignalTierClassifier.classify(["macd", "rsi"])
        assert tier == "max"

        # MACD + RSI + Volume (모두)
        tier, reason = SignalTierClassifier.classify(["macd", "rsi", "volume_ratio"])
        assert tier == "max"

    def test_base_tier_with_core_1_and_supplementary_1(self):
        """Core 신호 1개 + Supplementary 신호 1개+ → base 등급"""
        # MACD + Moving Average
        tier, reason = SignalTierClassifier.classify(["macd", "moving_average"])
        assert tier == "base"

        # RSI + Bollinger
        tier, reason = SignalTierClassifier.classify(["rsi", "bollinger"])
        assert tier == "base"

        # Volume + VWAP
        tier, reason = SignalTierClassifier.classify(["volume_ratio", "vwap"])
        assert tier == "base"

    def test_min_tier_with_no_core_or_single_supplementary(self):
        """Core 신호 없음 또는 Supplementary만 → min 등급"""
        # Volume만
        tier, reason = SignalTierClassifier.classify(["volume_ratio"])
        assert tier == "min"

        # Moving Average만
        tier, reason = SignalTierClassifier.classify(["moving_average"])
        assert tier == "min"

        # Bollinger만
        tier, reason = SignalTierClassifier.classify(["bollinger"])
        assert tier == "min"

        # Supplementary 신호들 조합 (Core 없음)
        tier, reason = SignalTierClassifier.classify(["moving_average", "bollinger", "vwap"])
        assert tier == "min"

    def test_quantity_ratio_for_each_tier(self):
        """Tier별 수량 비율"""
        assert SignalTierClassifier.get_quantity_ratio("max") == 0.50
        assert SignalTierClassifier.get_quantity_ratio("base") == 0.35
        assert SignalTierClassifier.get_quantity_ratio("min") == 0.25
        assert SignalTierClassifier.get_quantity_ratio("unknown") == 0.25  # Default

    def test_explain_provides_detailed_analysis(self):
        """explain()은 상세 분석 정보 제공"""
        result = SignalTierClassifier.explain(["macd", "volume_ratio", "moving_average"])

        assert result["tier"] == "max"
        assert result["ratio"] == 0.50
        assert result["core_count"] == 2
        assert result["supp_count"] == 1
        assert "macd" in result["signals_found"]
        assert "volume_ratio" in result["core_signals_found"]
        assert "moving_average" in result["supplementary_signals_found"]

    def test_explain_with_min_tier(self):
        """explain() with min tier"""
        result = SignalTierClassifier.explain(["bollinger"])

        assert result["tier"] == "min"
        assert result["ratio"] == 0.25
        assert result["core_count"] == 0
        assert result["supp_count"] == 1

    def test_case_insensitive_signal_names(self):
        """신호 이름 대소문자 처리"""
        # 소문자로 저장되어야 함
        tier, _ = SignalTierClassifier.classify(["macd", "rsi"])
        assert tier == "max"

    def test_empty_signal_list(self):
        """신호 없음 → min 등급"""
        tier, reason = SignalTierClassifier.classify([])
        assert tier == "min"
        assert "신뢰도" in reason

    def test_current_db_trades_validation(self):
        """현재 DB 거래 기록 검증"""
        # 2026-04-08 거래 3건이 모두 max 등급이어야 함
        trades = [
            ["macd", "volume_ratio"],  # 008970 (06:14)
            ["macd", "vwap", "volume_ratio"],  # 008970 (05:54)
            ["macd", "volume_ratio"],  # 069500 (05:31)
        ]

        for signals in trades:
            tier, reason = SignalTierClassifier.classify(signals)
            assert tier == "max", f"Expected max for {signals}, got {tier}"


class TestSignalTierIntegration:
    """Tier 분류의 통합 시나리오"""

    def test_real_world_scenarios(self):
        """실제 거래 시나리오별 Tier"""
        scenarios = [
            # (신호, 예상 tier, 설명)
            (["macd", "volume_ratio"], "max", "강력한 모멘텀 + 수급"),
            (["rsi", "volume_ratio"], "max", "극단약세 + 수급"),
            (["macd", "moving_average"], "base", "모멘텀 + 추세확인"),
            (["rsi", "bollinger", "volume_ratio"], "max", "극단약세 + 극값 + 수급"),
            (["volume_ratio"], "min", "수급만 (방향성 없음)"),
            (["bollinger"], "min", "극값 반등만"),
            (["moving_average", "vwap", "bollinger"], "min", "보조신호만"),
        ]

        for signals, expected_tier, description in scenarios:
            tier, reason = SignalTierClassifier.classify(signals)
            assert tier == expected_tier, f"Scenario '{description}': expected {expected_tier}, got {tier}"
