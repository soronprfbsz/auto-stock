"""스캘핑 신호 조합 Tier 분류기

신뢰도 기반 신호 조합을 분석하여 매수 수량 tier(max/base/min)를 결정.
- Core signals: MACD, RSI, Volume Ratio (진입의 필수 요소)
- Supplementary: VWAP, Bollinger, Moving Average (보조 확인 지표)
"""


class SignalTierClassifier:
    """진입 신호의 신뢰도 기반 티어 분류

    신호의 '개수'가 아닌 '조합의 질'을 평가하여 매수 수량을 결정.
    - max (50%): Core 신호 2개 이상
    - base (35%): Core 신호 1개 + Supplementary 신호 1개 이상
    - min (25%): 그 외 (신뢰도 낮은 조합)
    """

    # 진입의 핵심 3대 지표: 이 중 몇 개가 있는가가 진입 신뢰도의 핵심
    CORE_SIGNALS = {"macd", "rsi", "volume_ratio"}

    # 보조 확인 지표: Core 신호의 신뢰도를 강화하는 필터
    SUPPLEMENTARY = {"vwap", "bollinger", "moving_average"}

    # Tier별 규칙 (순서대로 확인)
    TIER_RULES = [
        {
            "name": "max",
            "ratio": 0.50,
            "condition": lambda core_count, supp_count: core_count >= 2,
            "description": "핵심 신호 2개 이상 (MACD, RSI, Volume 중)",
        },
        {
            "name": "base",
            "ratio": 0.35,
            "condition": lambda core_count, supp_count: core_count >= 1 and supp_count >= 1,
            "description": "핵심 신호 1개 + 보조 신호 1개 이상",
        },
        {
            "name": "min",
            "ratio": 0.25,
            "condition": lambda core_count, supp_count: True,
            "description": "신뢰도 낮은 조합 (Volume만, 단일 신호 등)",
        },
    ]

    @classmethod
    def classify(cls, signal_names: list[str]) -> tuple[str, str]:
        """신호 조합을 분석하여 tier와 이유 반환

        Args:
            signal_names: 감지된 신호 이름 리스트 (예: ["macd", "volume_ratio"])

        Returns:
            (tier, reason): tier는 "max"|"base"|"min", reason은 분류 근거
        """
        signal_set = set(signal_names)
        core_count = len(signal_set & cls.CORE_SIGNALS)
        supp_count = len(signal_set & cls.SUPPLEMENTARY)

        for rule in cls.TIER_RULES:
            if rule["condition"](core_count, supp_count):
                return rule["name"], rule["description"]

        return "min", "신뢰도 낮음"

    @classmethod
    def get_quantity_ratio(cls, tier: str) -> float:
        """Tier에 따른 매수 수량 비율 반환

        Args:
            tier: "max"|"base"|"min"

        Returns:
            float: 0.50(max), 0.35(base), 0.25(min)
        """
        tier_map = {"max": 0.50, "base": 0.35, "min": 0.25}
        return tier_map.get(tier, 0.25)

    @classmethod
    def explain(cls, signal_names: list[str]) -> dict:
        """신호 분석 결과를 상세히 반환 (디버깅/로깅용)

        Args:
            signal_names: 감지된 신호 이름 리스트

        Returns:
            dict: 분석 결과 상세정보
        """
        signal_set = set(signal_names)
        core_signals_found = signal_set & cls.CORE_SIGNALS
        supp_signals_found = signal_set & cls.SUPPLEMENTARY

        tier, reason = cls.classify(signal_names)
        ratio = cls.get_quantity_ratio(tier)

        return {
            "tier": tier,
            "ratio": ratio,
            "reason": reason,
            "signals_found": list(signal_set),
            "core_signals_found": list(core_signals_found),
            "supplementary_signals_found": list(supp_signals_found),
            "core_count": len(core_signals_found),
            "supp_count": len(supp_signals_found),
        }
