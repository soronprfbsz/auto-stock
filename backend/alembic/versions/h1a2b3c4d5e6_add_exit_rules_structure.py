"""add exit_rules structure to strategy_config

기존 flat 키(stop_loss_pct, take_profit_pct 등)를 보존하면서
새 exit_rules 구조를 config JSONB에 추가하는 데이터 마이그레이션.

Revision ID: h1a2b3c4d5e6
Revises: g1a2b3c4d5e6
Create Date: 2026-04-09
"""

import json

import sqlalchemy as sa
from alembic import op

revision = "h1a2b3c4d5e6"
down_revision = "g1a2b3c4d5e6"
branch_labels = None
depends_on = None

# 전략별 exit_rules 새 구조 매핑
EXIT_RULES_MAP: dict[str, dict] = {
    "swing": {
        "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.05},
        "take_profit": {"is_enabled": True, "mode": "fixed", "pct": 0.10},
        "partial_take_profit": {
            "is_enabled": True,
            "levels": [{"pct": 0.06, "sell_ratio": 0.5}],
        },
        "trailing_stop": {"is_enabled": False},
        "max_hold": {"is_enabled": True, "mode": "days", "value": 10},
        "no_reaction": {"is_enabled": True, "days": 3, "min_profit_pct": 0.01},
        "fast_fail": {"is_enabled": False},
        "force_exit": {"is_enabled": False},
    },
    "swing_rsi_momentum": {
        "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.05},
        "take_profit": {"is_enabled": True, "mode": "fixed", "pct": 0.03},
        "partial_take_profit": {"is_enabled": False, "levels": []},
        "trailing_stop": {"is_enabled": False},
        "max_hold": {"is_enabled": True, "mode": "days", "value": 10},
        "no_reaction": {"is_enabled": False},
        "fast_fail": {"is_enabled": False},
        "force_exit": {"is_enabled": False},
        "custom": {"rsi_exit_threshold": 70, "bollinger_upper_exit": True},
    },
    "scalping": {
        "stop_loss": {
            "is_enabled": True,
            "mode": "atr",
            "atr_multiplier": 2.0,
            "min_pct": -0.01,
            "max_pct": -0.02,
        },
        "take_profit": {"is_enabled": True, "mode": "fixed", "pct": 0.02, "atr_multiplier": 2.0},
        "partial_take_profit": {
            "is_enabled": True,
            "levels": [{"pct": 0.01, "sell_ratio": 0.4}],
        },
        "trailing_stop": {
            "is_enabled": True,
            "atr_multiplier": 1.5,
            "is_activate_after_partial": True,
        },
        "max_hold": {"is_enabled": True, "mode": "minutes", "value": 12},
        "no_reaction": {"is_enabled": False},
        "fast_fail": {"is_enabled": False},
        "force_exit": {"is_enabled": False},
    },
    "daytrading": {
        "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.022, "atr_multiplier": 1.5},
        "take_profit": {"is_enabled": True, "mode": "fixed", "pct": 0.045},
        "partial_take_profit": {
            "is_enabled": True,
            "levels": [{"pct": 0.025, "sell_ratio": 0.5}],
        },
        "trailing_stop": {"is_enabled": False},
        "max_hold": {"is_enabled": False},
        "no_reaction": {"is_enabled": False},
        "fast_fail": {"is_enabled": True, "minutes": 3, "threshold_pct": 0.0},
        "force_exit": {"is_enabled": False},
        "custom": {"vwap_exit": True, "post_partial_vwap_exit": True},
    },
    "closing_price": {
        "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.05},
        "take_profit": {"is_enabled": True, "mode": "fixed", "pct": 0.05},
        "partial_take_profit": {"is_enabled": False, "levels": []},
        "trailing_stop": {"is_enabled": False},
        "max_hold": {"is_enabled": False},
        "no_reaction": {"is_enabled": False},
        "fast_fail": {"is_enabled": False},
        "force_exit": {"is_enabled": True, "hour": 10, "minute": 0},
    },
    "breakout": {
        "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.03},
        "take_profit": {"is_enabled": True, "mode": "fixed", "pct": 0.07},
        "partial_take_profit": {"is_enabled": False, "levels": []},
        "trailing_stop": {"is_enabled": False},
        "max_hold": {"is_enabled": False},
        "no_reaction": {"is_enabled": False},
        "fast_fail": {"is_enabled": False},
        "force_exit": {"is_enabled": True, "hour": 10, "minute": 0},
    },
    "pullback": {
        "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.04},
        "take_profit": {"is_enabled": True, "mode": "fixed", "pct": 0.05},
        "partial_take_profit": {
            "is_enabled": True,
            "levels": [
                {"pct": 0.02, "sell_ratio": 0.33},
                {"pct": 0.04, "sell_ratio": 0.33},
                {"pct": 0.05, "sell_ratio": 1.0},
            ],
        },
        "trailing_stop": {"is_enabled": False},
        "max_hold": {"is_enabled": False},
        "no_reaction": {"is_enabled": False},
        "fast_fail": {"is_enabled": False},
        "force_exit": {"is_enabled": True, "hour": 10, "minute": 30},
    },
}


def upgrade() -> None:
    conn = op.get_bind()

    rows = conn.execute(sa.text("SELECT id, config FROM strategy_config WHERE category = 'strategy'")).fetchall()

    for row in rows:
        config = row.config if isinstance(row.config, dict) else json.loads(row.config)
        strategy_type = config.get("strategy_type", "")

        # 이미 새 구조가 있으면 건너뜀
        existing_er = config.get("exit_rules", {})
        if isinstance(existing_er, dict) and isinstance(existing_er.get("stop_loss"), dict):
            continue

        new_exit_rules = EXIT_RULES_MAP.get(strategy_type)
        if not new_exit_rules:
            continue

        # 사용자가 수정한 값이 있으면 반영
        new_er = _merge_user_overrides(config, new_exit_rules, strategy_type)
        config["exit_rules"] = new_er

        conn.execute(
            sa.text("UPDATE strategy_config SET config = :config WHERE id = :id"),
            {"config": json.dumps(config, ensure_ascii=False), "id": row.id},
        )


def downgrade() -> None:
    conn = op.get_bind()

    rows = conn.execute(sa.text("SELECT id, config FROM strategy_config WHERE category = 'strategy'")).fetchall()

    for row in rows:
        config = row.config if isinstance(row.config, dict) else json.loads(row.config)
        strategy_type = config.get("strategy_type", "")
        exit_rules = config.get("exit_rules", {})

        # 새 구조가 아니면 건너뜀
        if not isinstance(exit_rules.get("stop_loss"), dict):
            continue

        # scalping/daytrading: 기존 flat exit_rules로 복원
        if strategy_type == "scalping":
            config["exit_rules"] = _restore_scalping_flat(exit_rules)
        elif strategy_type == "daytrading":
            config["exit_rules"] = _restore_daytrading_flat(exit_rules)
        else:
            # 다른 전략: exit_rules 키 자체 제거 (flat 키는 config 루트에 이미 있음)
            config.pop("exit_rules", None)

        conn.execute(
            sa.text("UPDATE strategy_config SET config = :config WHERE id = :id"),
            {"config": json.dumps(config, ensure_ascii=False), "id": row.id},
        )


def _merge_user_overrides(config: dict, default_er: dict, strategy_type: str) -> dict:
    """사용자가 DB에서 수정한 flat 키 값이 있으면 새 구조에 반영."""
    import copy

    er = copy.deepcopy(default_er)

    # flat 키 소스: scalping/daytrading은 exit_rules 안, 나머지는 config 루트
    flat = config.get("exit_rules", {}) if isinstance(config.get("exit_rules"), dict) else config

    # stop_loss_pct 사용자 수정 반영
    if "stop_loss_pct" in flat or "stop_loss_pct" in config:
        user_sl = flat.get("stop_loss_pct", config.get("stop_loss_pct"))
        if user_sl is not None:
            er["stop_loss"]["pct"] = user_sl

    # take_profit_pct 사용자 수정 반영
    if "take_profit_pct" in flat or "take_profit_pct" in config:
        user_tp = flat.get("take_profit_pct", config.get("take_profit_pct"))
        if user_tp is not None:
            er["take_profit"]["pct"] = user_tp

    # morning_exit 시간 반영
    if "morning_exit_hour" in config:
        er.setdefault("force_exit", {})
        er["force_exit"]["hour"] = config["morning_exit_hour"]
        er["force_exit"]["minute"] = config.get("morning_exit_minute", 0)

    return er


def _restore_scalping_flat(exit_rules: dict) -> dict:
    """스캘핑 새 구조 → 기존 flat exit_rules 복원."""
    sl = exit_rules.get("stop_loss", {})
    tp = exit_rules.get("take_profit", {})
    ptp = exit_rules.get("partial_take_profit", {})
    ts = exit_rules.get("trailing_stop", {})
    mh = exit_rules.get("max_hold", {})

    levels = ptp.get("levels", [])
    return {
        "stop_loss_atr_multiplier": sl.get("atr_multiplier", 2.0),
        "take_profit_atr_multiplier": tp.get("atr_multiplier", 2.0),
        "take_profit_pct": tp.get("pct", 0.02),
        "partial_take_profit_pct": levels[0]["pct"] if levels else 0.01,
        "partial_take_profit_ratio": levels[0]["sell_ratio"] if levels else 0.4,
        "min_stop_loss_pct": sl.get("min_pct", -0.01),
        "max_stop_loss_pct": sl.get("max_pct", -0.02),
        "trailing_stop_enabled": ts.get("is_enabled", True),
        "trailing_stop_atr_multiplier": ts.get("atr_multiplier", 1.5),
        "max_hold_minutes": mh.get("value", 12) if mh.get("mode") == "minutes" else 12,
    }


def _restore_daytrading_flat(exit_rules: dict) -> dict:
    """데이트레이딩 새 구조 → 기존 flat exit_rules 복원."""
    sl = exit_rules.get("stop_loss", {})
    tp = exit_rules.get("take_profit", {})
    ptp = exit_rules.get("partial_take_profit", {})
    ff = exit_rules.get("fast_fail", {})

    levels = ptp.get("levels", [])
    return {
        "stop_loss_pct": sl.get("pct", -0.022),
        "fast_fail_minutes": ff.get("minutes", 3),
        "take_profit_1_pct": levels[0]["pct"] if levels else 0.025,
        "take_profit_1_ratio": levels[0]["sell_ratio"] if levels else 0.5,
        "take_profit_2_pct": tp.get("pct", 0.045),
    }
