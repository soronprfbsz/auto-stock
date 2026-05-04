"""공통 청산(exit) 관리 베이스 — 전략별 ExitManager 가 재사용한다.

Phase 5 리팩토링: scalping / daytrading ExitManager 에 중복되어 있던
상태 관리(`_entry_times`, `_partial_done`), 손절/익절 가격 계산,
net profit 판정, 시간 경과 판정 등을 이 모듈로 모았다.

전략별 고유 로직(VWAP 이탈, trailing stop, ATR clamp 방식 등)은
각 서브클래스가 그대로 유지한다. 이 모듈은 "동일한 판정은 한 곳에서"
라는 목표만 담고 있으며, **기존 판정 기준/순서/임계값은 변경하지 않는다.**
"""

from __future__ import annotations

from datetime import datetime, timezone

from app.worker.trading.executor.risk_manager import COMMISSION_RATE, TAX_RATE, calculate_net_profit
from app.worker.trading.exit.parser import resolve_exit_config
from app.worker.trading.exit.schema import ExitRulesConfig


# ---------------------------------------------------------------------------
# 순수 함수 헬퍼 — 상태 없음
# ---------------------------------------------------------------------------


def load_exit_rules(config: dict | None, strategy_type: str) -> ExitRulesConfig:
    """전략 dict 를 받아 ExitRulesConfig 로 파싱한다.

    ExitManager 들은 모두 ``{"exit_rules": config}`` 로 감싸서
    resolve_exit_config 를 호출해 왔다. 동일 동작을 한 곳으로 모은다.
    """
    return resolve_exit_config(
        {"exit_rules": config} if config else None,
        strategy_type=strategy_type,
    )


def has_net_profit(buy_price: float, sell_price: float, quantity: int = 1) -> bool:
    """수수료/세금을 반영한 순수익이 양수인지 판정한다.

    scalping 은 수량 기반(1주 미만이면 1주로 clamp), daytrading 은 1주 기준.
    기존 동작을 그대로 유지하기 위해 quantity 는 인자로 받는다.
    """
    return calculate_net_profit(buy_price, sell_price, max(1, quantity)) > 0


def compute_breakeven_price(buy_price: float) -> float:
    """수수료+세금을 포함한 손익분기 매도가.

    매수 비용 = buy_price × (1 + COMMISSION_RATE)
    매도 수취 = sell_price × (1 - COMMISSION_RATE - TAX_RATE)
    손익분기: 매도 수취 ≥ 매수 비용
    → sell_price ≥ buy_price × (1 + COMMISSION_RATE) / (1 - COMMISSION_RATE - TAX_RATE)
    """
    return buy_price * (1 + COMMISSION_RATE) / (1 - COMMISSION_RATE - TAX_RATE)


def compute_fixed_stop_price(buy_price: float, stop_loss_pct: float) -> float:
    """고정 % 손절가."""
    return buy_price * (1 + stop_loss_pct)


def compute_atr_stop_price_clamped(
    buy_price: float,
    atr: float,
    atr_multiplier: float,
    min_pct: float,
    max_pct: float,
) -> float:
    """ATR 손절가를 min/max 범위로 clamp 한다 (scalping 방식).

    기존 scalping ExitManager 로직 그대로:
        atr_stop_pct = -(atr * mult / buy_price)
        bounded = min(min_pct, max(max_pct, atr_stop_pct))
        price = buy_price * (1 + bounded)
    """
    if atr <= 0:
        return buy_price * (1 + min_pct)
    atr_stop_pct = -((atr * atr_multiplier) / buy_price)
    bounded_stop_pct = min(min_pct, max(max_pct, atr_stop_pct))
    return buy_price * (1 + bounded_stop_pct)


def narrower_stop_price(fixed_stop: float, atr_stop: float) -> float:
    """고정 손절가와 ATR 손절가 중 "더 타이트한 쪽"(가격이 높은 쪽)을 선택한다.

    daytrading 방식: 손절가가 높을수록 손절 폭이 좁음.
    """
    return max(fixed_stop, atr_stop)


def wider_stop_price(fixed_stop: float, atr_stop: float) -> float:
    """고정 손절가와 ATR 손절가 중 "더 넓은 쪽"(가격이 낮은 쪽)을 선택한다.

    변동성 큰 종목에서 ATR×N 으로 자동 확장된 손절을 우선 사용해 일시 후퇴를 흡수.
    narrower 정책이 변동성 종목을 너무 일찍 cut 한다는 운영 데이터 기반 선택지.
    """
    return min(fixed_stop, atr_stop)


def compute_take_profit_price(buy_price: float, pct: float) -> float:
    return buy_price * (1 + pct)


def compute_atr_take_profit_price(buy_price: float, atr: float, atr_multiplier: float) -> float:
    return buy_price + (atr * atr_multiplier)


def seconds_since(entry_time: datetime | None) -> float | None:
    """entry_time 이후 경과 초. None 이면 None."""
    if entry_time is None:
        return None
    return (datetime.now(timezone.utc) - entry_time).total_seconds()


def is_minutes_elapsed(entry_time: datetime | None, minutes: int) -> bool:
    """진입 후 `minutes` 분이 경과했는지."""
    if minutes <= 0 or entry_time is None:
        return False
    elapsed = seconds_since(entry_time)
    return elapsed is not None and elapsed >= minutes * 60


# ---------------------------------------------------------------------------
# 상태 믹스인 — 공통 딕셔너리 관리
# ---------------------------------------------------------------------------


class ExitStateMixin:
    """종목별 청산 상태 (진입 시각, 분할 익절 완료) 관리 믹스인.

    전략별 ExitManager 가 상속해서 사용한다. 서브클래스는 고유 상태
    (예: scalping 의 high_watermark, daytrading 의 recent_lows)를
    자체적으로 유지할 수 있다.
    """

    def __init__(self) -> None:
        self._entry_times: dict[str, datetime] = {}
        self._partial_done: set[str] = set()

    # --- 진입/정리 ---

    def _record_entry_time(self, stock_code: str) -> None:
        self._entry_times[stock_code] = datetime.now(timezone.utc)
        self._partial_done.discard(stock_code)

    def _clear_state(self, stock_code: str) -> None:
        self._entry_times.pop(stock_code, None)
        self._partial_done.discard(stock_code)

    # --- 조회 ---

    def _get_entry_time(self, stock_code: str) -> datetime | None:
        return self._entry_times.get(stock_code)

    def _is_partial_done(self, stock_code: str) -> bool:
        return stock_code in self._partial_done

    def _mark_partial_done(self, stock_code: str) -> None:
        self._partial_done.add(stock_code)
