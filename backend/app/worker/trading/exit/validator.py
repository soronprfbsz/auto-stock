"""exit_rules 밸리데이터 — 범위 제한 + 안전 경고

validate_exit_rules(config) → (warnings, errors)
  - warnings: UI에 표시할 주의사항 (예: 손절 비활성화)
  - errors: 저장 차단 사유 (예: 손절 범위 초과)
"""

from __future__ import annotations

from app.worker.trading.exit.schema import ExitRulesConfig

# 범위 제한 상수
STOP_LOSS_MIN_PCT = -0.30  # 최대 -30%
STOP_LOSS_MAX_PCT = 0.0  # 0% 이상 불가 (양수 손절 불가)
TAKE_PROFIT_MIN_PCT = 0.0
TAKE_PROFIT_MAX_PCT = 0.50  # 최대 +50%
PARTIAL_SELL_RATIO_MIN = 0.0
PARTIAL_SELL_RATIO_MAX = 1.0
MAX_HOLD_DAYS_MAX = 365
MAX_HOLD_MINUTES_MAX = 1440  # 24시간


def validate_exit_rules(
    config: ExitRulesConfig,
) -> tuple[list[str], list[str]]:
    """exit_rules 설정을 검증한다.

    Returns:
        (warnings, errors) 튜플.
        warnings: 주의사항 목록 (저장 가능하지만 UI에 경고 표시).
        errors: 오류 목록 (저장 차단).
    """
    warnings: list[str] = []
    errors: list[str] = []

    _validate_stop_loss(config, warnings, errors)
    _validate_take_profit(config, warnings, errors)
    _validate_partial_take_profit(config, warnings, errors)
    _validate_trailing_stop(config, warnings, errors)
    _validate_max_hold(config, warnings, errors)
    _validate_force_exit(config, errors)
    _validate_fast_fail(config, errors)

    return warnings, errors


def _validate_stop_loss(
    config: ExitRulesConfig,
    warnings: list[str],
    errors: list[str],
) -> None:
    sl = config.stop_loss
    if not sl.is_enabled:
        warnings.append("손절이 비활성화되면 무제한 손실이 발생할 수 있습니다")
        return

    if sl.mode == "fixed":
        if not (STOP_LOSS_MIN_PCT <= sl.pct <= STOP_LOSS_MAX_PCT):
            errors.append(
                f"손절 비율은 {STOP_LOSS_MIN_PCT:.0%}~{STOP_LOSS_MAX_PCT:.0%} 범위여야 합니다 (현재: {sl.pct:.2%})"
            )
    elif sl.mode == "atr":
        if sl.atr_multiplier <= 0:
            errors.append("ATR 손절 배수는 0보다 커야 합니다")
        if sl.min_pct != 0 and not (STOP_LOSS_MIN_PCT <= sl.min_pct <= STOP_LOSS_MAX_PCT):
            errors.append(f"ATR 손절 최소 비율 범위 초과: {sl.min_pct:.2%}")
        if sl.max_pct != 0 and not (STOP_LOSS_MIN_PCT <= sl.max_pct <= STOP_LOSS_MAX_PCT):
            errors.append(f"ATR 손절 최대 비율 범위 초과: {sl.max_pct:.2%}")


def _validate_take_profit(
    config: ExitRulesConfig,
    warnings: list[str],
    errors: list[str],
) -> None:
    tp = config.take_profit
    if not tp.is_enabled:
        warnings.append("익절이 비활성화되어 있습니다")
        return

    if tp.mode == "fixed":
        if not (TAKE_PROFIT_MIN_PCT <= tp.pct <= TAKE_PROFIT_MAX_PCT):
            errors.append(
                f"익절 비율은 {TAKE_PROFIT_MIN_PCT:.0%}~{TAKE_PROFIT_MAX_PCT:.0%} 범위여야 합니다 (현재: {tp.pct:.2%})"
            )
    elif tp.mode == "atr":
        if tp.atr_multiplier <= 0:
            errors.append("ATR 익절 배수는 0보다 커야 합니다")


def _validate_partial_take_profit(
    config: ExitRulesConfig,
    warnings: list[str],
    errors: list[str],
) -> None:
    ptp = config.partial_take_profit
    if not ptp.is_enabled:
        return

    if not ptp.levels:
        errors.append("분할 익절이 활성화되었지만 단계가 비어 있습니다")
        return

    for i, level in enumerate(ptp.levels):
        if not (TAKE_PROFIT_MIN_PCT < level.pct <= TAKE_PROFIT_MAX_PCT):
            errors.append(f"분할 익절 {i + 1}단계 비율 범위 초과: {level.pct:.2%}")
        if not (PARTIAL_SELL_RATIO_MIN < level.sell_ratio <= PARTIAL_SELL_RATIO_MAX):
            errors.append(f"분할 익절 {i + 1}단계 매도 비율 범위 초과: {level.sell_ratio}")

    # 단계별 수익률이 오름차순인지 확인
    pcts = [lv.pct for lv in ptp.levels]
    if pcts != sorted(pcts):
        warnings.append("분할 익절 단계가 수익률 오름차순이 아닙니다")


def _validate_trailing_stop(
    config: ExitRulesConfig,
    warnings: list[str],
    errors: list[str],
) -> None:
    ts = config.trailing_stop
    if not ts.is_enabled:
        return

    if ts.atr_multiplier <= 0:
        errors.append("트레일링 스탑 ATR 배수는 0보다 커야 합니다")


def _validate_max_hold(
    config: ExitRulesConfig,
    warnings: list[str],
    errors: list[str],
) -> None:
    mh = config.max_hold
    if not mh.is_enabled:
        return

    if mh.value <= 0:
        errors.append("최대 보유 기간은 0보다 커야 합니다")
    elif mh.mode == "days" and mh.value > MAX_HOLD_DAYS_MAX:
        errors.append(f"최대 보유 일수는 {MAX_HOLD_DAYS_MAX}일 이하여야 합니다")
    elif mh.mode == "minutes" and mh.value > MAX_HOLD_MINUTES_MAX:
        errors.append(f"최대 보유 시간은 {MAX_HOLD_MINUTES_MAX}분 이하여야 합니다")


def _validate_force_exit(config: ExitRulesConfig, errors: list[str]) -> None:
    fe = config.force_exit
    if not fe.is_enabled:
        return

    if not (0 <= fe.hour <= 23):
        errors.append(f"강제 청산 시각(시)은 0~23 범위여야 합니다: {fe.hour}")
    if not (0 <= fe.minute <= 59):
        errors.append(f"강제 청산 시각(분)은 0~59 범위여야 합니다: {fe.minute}")


def _validate_fast_fail(config: ExitRulesConfig, errors: list[str]) -> None:
    ff = config.fast_fail
    if not ff.is_enabled:
        return

    if ff.minutes <= 0:
        errors.append("빠른 실패 판정 시간은 0보다 커야 합니다")
