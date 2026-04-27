"""데이트레이딩 청산 관리

손절: 고정 -2.2% (ATR×2.0 중 좁은 쪽) / VWAP+저점 이탈
익절: 1차 +2.5% 40% / 2차 +4.5% 전량 / 분할 후 VWAP·저점 이탈
강제 청산: 15:00~15:05

fast_fail 미사용: ORB 돌파 후 OR 고가 부근 눌림(retest)은 정상 패턴이므로
시간 기반 조기 청산은 이 전략에 맞지 않음. 손절/-VWAP이탈로 하방 통제.

Phase 5 리팩토링: 공통 상태 관리와 손절/익절 계산은
``app.worker.trading.exit.manager`` 로 이동. 이 파일은 VWAP/저점 이탈
및 "좁은 쪽 손절" 같은 데이트레이딩 고유 로직만 유지한다.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import structlog

from app.worker.trading.exit import (
    ExitStateMixin,
    compute_fixed_stop_price,
    compute_take_profit_price,
    has_net_profit,
    load_exit_rules,
    narrower_stop_price,
)

logger = structlog.get_logger()


@dataclass
class DayExitSignal:
    stock_code: str
    reason: str  # stop_loss | fast_fail | vwap_exit | partial_tp | full_tp | post_partial_exit | force_exit
    current_price: float
    target_price: float
    sell_ratio: float = 1.0


class DayTradingExitManager(ExitStateMixin):
    """데이트레이딩 전용 청산 관리자"""

    def __init__(self, config: dict | None = None) -> None:
        super().__init__()
        ec = load_exit_rules(config, strategy_type="daytrading")

        self._stop_loss_pct: float = ec.stop_loss.pct
        self._fast_fail_minutes: int = ec.fast_fail.minutes if ec.fast_fail.is_enabled else 0
        levels = ec.partial_take_profit.levels
        self._tp1_pct: float = levels[0].pct if levels else 0.025
        self._tp1_ratio: float = levels[0].sell_ratio if levels else 0.5
        self._tp2_pct: float = ec.take_profit.pct
        self._atr_sl_mult: float = ec.stop_loss.atr_multiplier

        # 데이트레이딩 고유 상태
        self._entry_prices: dict[str, float] = {}
        self._recent_lows: dict[str, float] = {}  # 최근 3봉 저점 추적
        self._vwap_exit_confirm_count: dict[str, int] = {}  # VWAP 이탈 확인봉 카운터
        self._vwap_exit_confirm_required: int = 2  # 연속 N개 1분봉 확인 후 발동
        # Fix D-A: confirm 카운터를 봉(분) 단위로 — 같은 분 내 여러 tick 호출은 1만 carry.
        self._last_confirm_minute: dict[str, datetime] = {}
        # Fix D-B: 매수 직후 그레이스 — 매수가 근처 spread 노이즈로 즉시 발동되는 것을 방지.
        self._vwap_exit_grace_minutes: int = 5

    def record_entry(self, stock_code: str, buy_price: float) -> None:
        self._record_entry_time(stock_code)
        self._entry_prices[stock_code] = buy_price
        self._recent_lows.pop(stock_code, None)

    def update_candle_low(self, stock_code: str, recent_candle_lows: list[float]) -> None:
        """최근 3봉 저점을 갱신한다 (분할 익절 후 청산용)."""
        if recent_candle_lows:
            self._recent_lows[stock_code] = min(recent_candle_lows[-3:])

    def check_exit(
        self,
        stock_code: str,
        current_price: float,
        buy_price: float,
        intraday_vwap: float = 0.0,
        atr: float = 0.0,
        *,
        now: datetime | None = None,
    ) -> DayExitSignal | None:
        if buy_price <= 0:
            return None

        pnl_pct = (current_price - buy_price) / buy_price

        # 1. 고정 손절 (ATR 손절과 좁은 쪽 적용)
        stop_price = compute_fixed_stop_price(buy_price, self._stop_loss_pct)
        if atr is not None and atr > 0 and self._atr_sl_mult > 0:
            atr_stop = buy_price - atr * self._atr_sl_mult
            stop_price = narrower_stop_price(stop_price, atr_stop)  # 좁은 쪽 (높은 가격)
        if current_price <= stop_price:
            logger.info("데이트레이딩 손절", stock_code=stock_code, pnl=f"{pnl_pct:.2%}", strategy="daytrading")
            return DayExitSignal(
                stock_code=stock_code,
                reason="stop_loss",
                current_price=current_price,
                target_price=stop_price,
            )

        # fast_fail 미사용: ORB retest는 정상 패턴. 하방은 stop_loss/VWAP으로 통제.

        # 3. VWAP 이탈 손절 (VWAP 아래 + 직전 저점 이탈 + 확인봉 2개 연속)
        # Fix D (2026-04-27): 그레이스 타임 + 봉 단위 confirm 도입.
        #   - 매수 후 5분 미만은 평가 자체 skip (매수가 근처 spread 노이즈 무력화)
        #   - confirm_count는 분이 바뀐 호출에만 +1 — 같은 분 내 수십 tick은 1로 carry
        now_eval = now or datetime.now(timezone.utc)
        if intraday_vwap > 0 and current_price < intraday_vwap:
            recent_low = self._recent_lows.get(stock_code)
            if recent_low and current_price < recent_low:
                entry_time = self._get_entry_time(stock_code)
                in_grace = entry_time is not None and (
                    now_eval - entry_time < timedelta(minutes=self._vwap_exit_grace_minutes)
                )
                if not in_grace:
                    current_minute = now_eval.replace(second=0, microsecond=0)
                    last_minute = self._last_confirm_minute.get(stock_code)
                    if last_minute != current_minute:
                        count = self._vwap_exit_confirm_count.get(stock_code, 0) + 1
                        self._vwap_exit_confirm_count[stock_code] = count
                        self._last_confirm_minute[stock_code] = current_minute
                    else:
                        count = self._vwap_exit_confirm_count.get(stock_code, 0)
                    if count >= self._vwap_exit_confirm_required:
                        logger.info(
                            "데이트레이딩 VWAP+저점 이탈 (확인봉 충족)",
                            stock_code=stock_code,
                            price=current_price,
                            vwap=intraday_vwap,
                            low=recent_low,
                            confirm_count=count,
                            strategy="daytrading",
                        )
                        return DayExitSignal(
                            stock_code=stock_code,
                            reason="vwap_exit",
                            current_price=current_price,
                            target_price=intraday_vwap,
                        )
            else:
                # 저점 위로 복귀 → 카운트 리셋
                self._vwap_exit_confirm_count[stock_code] = 0
                self._last_confirm_minute.pop(stock_code, None)
        else:
            # VWAP 위로 복귀 → 카운트 리셋
            self._vwap_exit_confirm_count[stock_code] = 0
            self._last_confirm_minute.pop(stock_code, None)

        # 4. 1차 분할 익절 (+2.5% → 40%)
        # 단, 한 번에 전량 익절(_tp2_pct) 임계까지 도달했으면 분할 건너뛰고 full_tp 직행.
        # (시초가 갭 등으로 큰 폭 상승 시 분할 → 잔여라는 시간차 매도를 막음)
        if not self._is_partial_done(stock_code) and self._tp1_pct <= pnl_pct < self._tp2_pct:
            if has_net_profit(buy_price, current_price, quantity=1):
                self._mark_partial_done(stock_code)
                logger.info("데이트레이딩 1차 익절", stock_code=stock_code, pnl=f"{pnl_pct:.2%}", strategy="daytrading")
                return DayExitSignal(
                    stock_code=stock_code,
                    reason="partial_tp",
                    current_price=current_price,
                    target_price=compute_take_profit_price(buy_price, self._tp1_pct),
                    sell_ratio=self._tp1_ratio,
                )

        # 5. 2차 전량 익절 (+4.5%)
        if pnl_pct >= self._tp2_pct:
            if has_net_profit(buy_price, current_price, quantity=1):
                logger.info("데이트레이딩 2차 익절", stock_code=stock_code, pnl=f"{pnl_pct:.2%}", strategy="daytrading")
                return DayExitSignal(
                    stock_code=stock_code,
                    reason="full_tp",
                    current_price=current_price,
                    target_price=compute_take_profit_price(buy_price, self._tp2_pct),
                )

        # 6. 분할 익절 후 잔량 청산 (VWAP 이탈 또는 3봉 저점 이탈)
        if self._is_partial_done(stock_code):
            if intraday_vwap > 0 and current_price < intraday_vwap:
                logger.info("분할 후 VWAP 이탈 청산", stock_code=stock_code, strategy="daytrading")
                return DayExitSignal(
                    stock_code=stock_code,
                    reason="post_partial_exit",
                    current_price=current_price,
                    target_price=intraday_vwap,
                )
            recent_low = self._recent_lows.get(stock_code)
            if recent_low and current_price < recent_low:
                logger.info("분할 후 저점 이탈 청산", stock_code=stock_code, strategy="daytrading")
                return DayExitSignal(
                    stock_code=stock_code,
                    reason="post_partial_exit",
                    current_price=current_price,
                    target_price=recent_low,
                )

        return None

    def clear(self, stock_code: str) -> None:
        self._clear_state(stock_code)
        self._entry_prices.pop(stock_code, None)
        self._recent_lows.pop(stock_code, None)
        self._vwap_exit_confirm_count.pop(stock_code, None)
        self._last_confirm_minute.pop(stock_code, None)

    def reset_daily(self) -> None:
        self._entry_times.clear()
        self._entry_prices.clear()
        self._partial_done.clear()
        self._recent_lows.clear()
        self._vwap_exit_confirm_count.clear()
        self._last_confirm_minute.clear()
