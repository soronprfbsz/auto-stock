"""swing_ma20_pullback 엔진의 시장 레짐 캐시 초기화 회귀 테스트.

`_ma20_pullback_entry`는 `_rsi_momentum_entry`를 재사용하며, 그 메서드는
`self._rsi_regime_date` / `self._rsi_market_regime`를 읽는다. 두 필드가
RSI 분기(`if strategy_type == "swing_rsi_momentum"`)에서만 초기화되던
버그(37b09c6)로 swing_ma20_pullback 진입 시
`AttributeError: 'SwingEngine' object has no attribute '_rsi_regime_date'`
가 발생해 매수가 무산됐다. 두 필드는 전략 종류와 무관하게 __init__에서
초기화되어야 하고, MA20은 레짐 평가를 하지 않으므로 'normal'(=full position)을
기본값으로 유지해야 한다.
"""

from __future__ import annotations

from unittest.mock import MagicMock

from app.worker.trading.strategy.swing.engine import SwingEngine


def _build_engine(strategy_type: str) -> SwingEngine:
    return SwingEngine(
        db=MagicMock(),
        redis_client=MagicMock(),
        strategy_config={"strategy_type": strategy_type},
    )


def test_ma20_pullback_init_sets_regime_cache():
    """swing_ma20_pullback 엔진도 레짐 캐시 필드를 초기화한다 (AttributeError 방지)."""
    eng = _build_engine("swing_ma20_pullback")

    assert eng._rsi_regime_date == ""
    assert eng._rsi_market_regime == "normal"
    assert eng._is_rsi_momentum is False
    assert eng._is_ma20_pullback is True


def test_rsi_momentum_init_still_sets_regime_cache():
    """RSI 모멘텀 엔진도 기존대로 레짐 캐시를 초기화한다 (회귀 방지)."""
    eng = _build_engine("swing_rsi_momentum")

    assert eng._rsi_regime_date == ""
    assert eng._rsi_market_regime == "normal"
    assert eng._is_rsi_momentum is True
    assert eng._is_ma20_pullback is False


def test_disclosure_swing_init_sets_regime_cache():
    """공시 기반 기본 swing 엔진도 레짐 캐시 필드를 갖는다."""
    eng = _build_engine("swing")

    assert eng._rsi_regime_date == ""
    assert eng._rsi_market_regime == "normal"
    assert eng._is_rsi_momentum is False
    assert eng._is_ma20_pullback is False
