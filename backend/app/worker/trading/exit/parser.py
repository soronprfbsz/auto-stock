"""exit_rules 파서 — 새 구조 / 기존 flat 키 양쪽에서 ExitRulesConfig 생성

resolve_exit_config(config)
  1. config["exit_rules"] 가 새 구조(dict with "stop_loss" 등)면 직접 파싱
  2. 그렇지 않으면 기존 flat 키를 새 구조로 변환 (fallback)
  3. ExitRulesConfig 로 검증 후 반환
"""

from __future__ import annotations

import structlog

from app.worker.trading.exit.schema import (
    ExitRulesConfig,
    FastFailConfig,
    ForceExitConfig,
    MaxHoldConfig,
    NoReactionConfig,
    PartialLevel,
    PartialTakeProfitConfig,
    StopLossConfig,
    TakeProfitConfig,
    TrailingStopConfig,
)

logger = structlog.get_logger()


def resolve_exit_config(
    config: dict | None,
    *,
    strategy_type: str = "",
) -> ExitRulesConfig:
    """전략 config dict 에서 ExitRulesConfig 를 추출한다.

    Args:
        config: 전략 전체 config (DB JSONB).
        strategy_type: 로깅용 전략 이름.

    Returns:
        ExitRulesConfig — 새 구조이면 직접 파싱, 없으면 flat 키 fallback.
    """
    if not config:
        return ExitRulesConfig()

    exit_rules_raw = config.get("exit_rules")

    # 새 구조 감지: exit_rules 안에 stop_loss dict 가 있으면 새 구조
    if isinstance(exit_rules_raw, dict) and isinstance(exit_rules_raw.get("stop_loss"), dict):
        try:
            return ExitRulesConfig.model_validate(exit_rules_raw)
        except Exception:
            logger.warning(
                "exit_rules 새 구조 파싱 실패, flat fallback",
                strategy=strategy_type,
                exc_info=True,
            )

    # flat 키 fallback
    return _from_flat_keys(config, strategy_type)


def _from_flat_keys(config: dict, strategy_type: str) -> ExitRulesConfig:
    """기존 flat 키 구조를 ExitRulesConfig 로 변환한다."""
    # exit_rules 중첩이 있으면 (scalping/daytrading 기존 구조) 그 안에서 읽기
    flat = config.get("exit_rules", {}) if isinstance(config.get("exit_rules"), dict) else config

    # --- stop_loss ---
    sl_pct = flat.get("stop_loss_pct", config.get("stop_loss_pct", -0.05))
    sl_atr = flat.get("stop_loss_atr_multiplier", 0.0)
    sl_mode = "atr" if sl_atr > 0 else "fixed"
    stop_loss = StopLossConfig(
        is_enabled=True,
        mode=sl_mode,
        pct=sl_pct,
        atr_multiplier=sl_atr if sl_atr > 0 else 1.5,
        min_pct=flat.get("min_stop_loss_pct", 0.0),
        max_pct=flat.get("max_stop_loss_pct", 0.0),
    )

    # --- take_profit ---
    tp_atr = flat.get("take_profit_atr_multiplier", 0.0)
    tp_pct_raw = flat.get("take_profit_pct", config.get("take_profit_pct"))
    # daytrading: take_profit_2_pct 가 전량 익절
    if "take_profit_2_pct" in flat:
        tp_pct = flat["take_profit_2_pct"]
    elif tp_pct_raw is not None:
        tp_pct = tp_pct_raw
    elif tp_atr > 0:
        tp_pct = 0.0  # ATR 모드이면 고정 익절 비활성
    else:
        tp_pct = 0.05
    tp_mode = "atr" if (tp_atr > 0 and tp_pct == 0) else "fixed"
    take_profit = TakeProfitConfig(
        is_enabled=True,
        mode=tp_mode,
        pct=tp_pct,
        atr_multiplier=tp_atr if tp_atr > 0 else 2.0,
    )

    # --- partial_take_profit ---
    levels: list[PartialLevel] = []
    # pullback: partial_exit_levels 배열
    partial_exit_levels = config.get("partial_exit_levels", flat.get("partial_exit_levels"))
    if partial_exit_levels and isinstance(partial_exit_levels, list):
        n = len(partial_exit_levels)
        for i, pct in enumerate(partial_exit_levels):
            ratio = 1.0 if i == n - 1 else round(1.0 / n, 2)
            levels.append(PartialLevel(pct=pct, sell_ratio=ratio))
    # scalping/swing: partial_take_profit_pct + ratio
    elif flat.get("partial_take_profit_pct") or config.get("partial_take_profit_pct"):
        ptp = flat.get("partial_take_profit_pct", config.get("partial_take_profit_pct", 0))
        ptr = flat.get("partial_take_profit_ratio", config.get("partial_take_profit_ratio", 0.5))
        if ptp and ptp > 0:
            levels.append(PartialLevel(pct=ptp, sell_ratio=ptr))
    # daytrading: take_profit_1_pct + take_profit_1_ratio
    elif "take_profit_1_pct" in flat:
        levels.append(
            PartialLevel(
                pct=flat["take_profit_1_pct"],
                sell_ratio=flat.get("take_profit_1_ratio", 0.5),
            )
        )

    partial_take_profit = PartialTakeProfitConfig(
        is_enabled=len(levels) > 0,
        levels=levels,
    )

    # --- trailing_stop ---
    trailing_enabled = flat.get("trailing_stop_enabled", False)
    trailing_stop = TrailingStopConfig(
        is_enabled=trailing_enabled,
        atr_multiplier=flat.get("trailing_stop_atr_multiplier", 2.5),
        is_activate_after_partial=True,
    )

    # --- max_hold ---
    max_hold_days = config.get("max_hold_days", flat.get("max_hold_days", 0))
    max_hold_min = flat.get("max_hold_minutes", 0)
    if max_hold_days > 0:
        max_hold = MaxHoldConfig(is_enabled=True, mode="days", value=max_hold_days)
    elif max_hold_min > 0:
        max_hold = MaxHoldConfig(is_enabled=True, mode="minutes", value=max_hold_min)
    else:
        max_hold = MaxHoldConfig(is_enabled=False)

    # --- no_reaction ---
    nr_days = config.get("no_reaction_days", flat.get("no_reaction_days", 0))
    no_reaction = NoReactionConfig(
        is_enabled=nr_days > 0,
        days=nr_days if nr_days > 0 else 3,
    )

    # --- fast_fail ---
    ff_min = flat.get("fast_fail_minutes", 0)
    fast_fail = FastFailConfig(
        is_enabled=ff_min > 0,
        minutes=ff_min if ff_min > 0 else 3,
    )

    # --- force_exit ---
    fe_hour = config.get("morning_exit_hour", flat.get("morning_exit_hour", 0))
    fe_min = config.get("morning_exit_minute", flat.get("morning_exit_minute", 0))
    force_exit = ForceExitConfig(
        is_enabled=fe_hour > 0,
        hour=fe_hour,
        minute=fe_min,
    )

    return ExitRulesConfig(
        stop_loss=stop_loss,
        take_profit=take_profit,
        partial_take_profit=partial_take_profit,
        trailing_stop=trailing_stop,
        max_hold=max_hold,
        no_reaction=no_reaction,
        fast_fail=fast_fail,
        force_exit=force_exit,
    )
