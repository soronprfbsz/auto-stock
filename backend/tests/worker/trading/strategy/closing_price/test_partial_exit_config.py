"""closing_price/breakout 분할 익절 설정 파싱 테스트.

DB exit_rules.partial_take_profit 구조가 ClosingPriceEngine._cfg["partial_exit_levels"] 로
정확히 매핑되는지, 비활성/누락 시 기본 비활성([])이 유지되는지 검증한다.
"""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from app.worker.trading.strategy.closing_price.engine import ClosingPriceEngine, _DEFAULTS


def _make_engine(strategy_type: str, injected_config: dict) -> ClosingPriceEngine:
    """_load_config 만 단위 테스트하기 위해 외부 의존성을 모두 주입한다."""
    eng = ClosingPriceEngine.__new__(ClosingPriceEngine)
    eng._db = None
    eng._injected_config = injected_config
    eng._strategy_type = strategy_type
    eng._cfg = dict(_DEFAULTS)
    # position_sizing tier defaults
    eng._ps_min_ratio = 0.20
    eng._ps_base_ratio = 0.30
    eng._ps_max_ratio = 0.45
    eng._ps_tier_max_threshold = 80
    eng._ps_tier_base_threshold = 50
    # _parse_common_position_sizing 호출 회피 — 없는 속성 추가
    eng._parse_common_position_sizing = lambda *a, **kw: None
    return eng


@pytest.mark.asyncio
async def test_breakout_config_loads_partial_exit_levels():
    """breakout 의 DB 설정 (3단계 분할익절) 이 정확히 _cfg 로 매핑된다."""
    config = {
        "exit_rules": {
            "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.03},
            "take_profit": {"is_enabled": True, "mode": "fixed", "pct": 0.08},
            "force_exit": {"is_enabled": True, "hour": 10, "minute": 0},
            "partial_take_profit": {
                "is_enabled": True,
                "levels": [
                    {"pct": 0.03, "sell_ratio": 0.33},
                    {"pct": 0.05, "sell_ratio": 0.33},
                    {"pct": 0.08, "sell_ratio": 1.0},
                ],
            },
            "max_hold": {"is_enabled": False},
            "fast_fail": {"is_enabled": False},
            "no_reaction": {"is_enabled": False},
            "trailing_stop": {"is_enabled": False},
        },
    }
    eng = _make_engine("breakout", config)
    eng._db = AsyncMock()  # find_active_strategy_config 호출 회피용 — injected_config 사용

    # SettingRepository 가 호출되더라도 injected_config 가 있으면 무시되므로 monkeypatch 불필요
    await eng._load_config()

    assert eng._cfg["stop_loss_pct"] == -0.03
    assert eng._cfg["take_profit_pct"] == 0.08
    assert eng._cfg["morning_exit_hour"] == 10
    assert eng._cfg["morning_exit_minute"] == 0
    # 분할 익절 levels — tuple 변환 확인
    assert eng._cfg["partial_exit_levels"] == [
        (0.03, 0.33),
        (0.05, 0.33),
        (0.08, 1.0),
    ]


@pytest.mark.asyncio
async def test_closing_price_with_disabled_partial_keeps_levels_empty():
    """closing_price (Dante Core) 처럼 partial_take_profit 비활성이면 levels 빈 채로 유지."""
    config = {
        "exit_rules": {
            "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.05},
            "take_profit": {"is_enabled": True, "mode": "fixed", "pct": 0.05},
            "force_exit": {"is_enabled": True, "hour": 9, "minute": 30},
            "partial_take_profit": {"is_enabled": False, "levels": []},
            "max_hold": {"is_enabled": False},
            "fast_fail": {"is_enabled": False},
            "no_reaction": {"is_enabled": False},
            "trailing_stop": {"is_enabled": False},
        },
    }
    eng = _make_engine("closing_price", config)
    eng._db = AsyncMock()

    await eng._load_config()

    assert eng._cfg["stop_loss_pct"] == -0.05
    assert eng._cfg["take_profit_pct"] == 0.05
    assert eng._cfg["partial_exit_levels"] == []  # 단일 take_profit 동작 유지


@pytest.mark.asyncio
async def test_partial_levels_with_empty_array_disables():
    """levels 배열이 비어 있으면 is_enabled=true 라도 비활성으로 취급."""
    config = {
        "exit_rules": {
            "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.05},
            "take_profit": {"is_enabled": True, "mode": "fixed", "pct": 0.05},
            "force_exit": {"is_enabled": False},
            "partial_take_profit": {"is_enabled": True, "levels": []},
            "max_hold": {"is_enabled": False},
            "fast_fail": {"is_enabled": False},
            "no_reaction": {"is_enabled": False},
            "trailing_stop": {"is_enabled": False},
        },
    }
    eng = _make_engine("breakout", config)
    eng._db = AsyncMock()

    await eng._load_config()

    assert eng._cfg["partial_exit_levels"] == []


def test_defaults_contain_partial_exit_levels_empty():
    """_DEFAULTS 가 새 키를 빈 리스트로 노출 — 누락 방지 가드."""
    assert "partial_exit_levels" in _DEFAULTS
    assert _DEFAULTS["partial_exit_levels"] == []
