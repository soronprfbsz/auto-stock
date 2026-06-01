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
    wider_stop_price,
)

logger = structlog.get_logger()


@dataclass
class DayExitSignal:
    stock_code: str
    # stop_loss | fast_fail | vwap_exit | partial_tp | full_tp | trailing_stop | time_profit_lock | post_partial_exit | force_exit
    reason: str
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

        # 트레일링 익절(되밀림 보호) — 진입 후 고점이 activation_pct 이상 도달했고
        # 그 고점에서 drop_pct 이상 되밀리면 잔량 청산. 큰 승자는 천장까지 추격하되,
        # 익절선 도달 전 되밀려 손실로 가는 중간 승자를 구제한다(백테스트 2026-06-01).
        # is_enabled + 두 임계 모두 양수일 때만 활성. _max_pnl_pct(이미 추적)를 고점으로 사용.
        ts = ec.trailing_stop
        self._trail_activation_pct: float = ts.activation_pct
        self._trail_drop_pct: float = ts.drop_pct
        self._trail_enabled: bool = ts.is_enabled and ts.activation_pct > 0 and ts.drop_pct > 0

        # 시간 익절 마감(give-back 방어) — 컷오프(KST) 이후 수익 포지션을 전량 청산.
        # 오전~정오 고점을 오후에 반납하는 패턴 방어(2026-06-01 give-back 분석, cf +3.94%p).
        tpl = ec.time_profit_lock
        self._tpl_enabled: bool = tpl.is_enabled
        self._tpl_hour: int = tpl.hour
        self._tpl_minute: int = tpl.minute
        self._tpl_min_pnl_pct: float = tpl.min_pnl_pct

        # 데이트레이딩 고유 상태
        self._entry_prices: dict[str, float] = {}
        self._recent_lows: dict[str, float] = {}  # 최근 3봉 저점 추적
        self._vwap_exit_confirm_count: dict[str, int] = {}  # VWAP 이탈 확인봉 카운터
        self._vwap_exit_confirm_required: int = 2  # 연속 N개 1분봉 확인 후 발동
        # Fix D-A: confirm 카운터를 봉(분) 단위로 — 같은 분 내 여러 tick 호출은 1만 carry.
        self._last_confirm_minute: dict[str, datetime] = {}
        # Fix D-B: 매수 직후 그레이스 — 매수가 근처 spread 노이즈로 즉시 발동되는 것을 방지.
        self._vwap_exit_grace_minutes: int = 5
        # 보유 중 최고 pnl 추적 — 짧은 spike 가 tick eval 사이에 묻혀 partial 미발동되는
        # 케이스 방어 (운영 데이터 #9 보성파워텍: hold_max +3.69% 후 SL hit + 폭등).
        self._max_pnl_pct: dict[str, float] = {}
        # post_partial_exit 확인봉 카운터 — 잔여 청산도 main vwap_exit 와 동일하게
        # 연속 2개 분봉 확인 후 발동. 잔여를 일시 dip 에서 너무 일찍 cut 하던 패턴 방어.
        self._post_partial_confirm_count: dict[str, int] = {}
        self._last_post_partial_minute: dict[str, datetime] = {}
        self._post_partial_confirm_required: int = 2

    def record_entry(self, stock_code: str, buy_price: float) -> None:
        self._record_entry_time(stock_code)
        self._entry_prices[stock_code] = buy_price
        self._recent_lows.pop(stock_code, None)
        self._max_pnl_pct.pop(stock_code, None)
        self._post_partial_confirm_count.pop(stock_code, None)
        self._last_post_partial_minute.pop(stock_code, None)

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
        # 보유 중 최고 pnl 갱신 — partial 단기 spike 방어용 latched trigger 에 사용.
        prev_max = self._max_pnl_pct.get(stock_code, 0.0)
        if pnl_pct > prev_max:
            self._max_pnl_pct[stock_code] = pnl_pct
        max_pnl_pct = self._max_pnl_pct.get(stock_code, 0.0)

        # 1. 고정 손절 (ATR 손절과 더 넓은 쪽 적용 — 변동성 큰 종목 일시 후퇴 흡수)
        stop_price = compute_fixed_stop_price(buy_price, self._stop_loss_pct)
        if atr is not None and atr > 0 and self._atr_sl_mult > 0:
            atr_stop = buy_price - atr * self._atr_sl_mult
            stop_price = wider_stop_price(stop_price, atr_stop)  # 더 넓은 쪽 (낮은 가격)
        if current_price <= stop_price:
            logger.info("데이트레이딩 손절", stock_code=stock_code, pnl=f"{pnl_pct:.2%}", strategy="daytrading")
            return DayExitSignal(
                stock_code=stock_code,
                reason="stop_loss",
                current_price=current_price,
                target_price=stop_price,
            )

        # 1-b. 시간 익절 마감 — 컷오프(KST) 이후 수익 포지션 전량 청산(give-back 방어).
        # 손절(위)이 우선이고, 전량익절(+4.5%)은 pnl < tp2 가드로 보존. 그 외엔 vwap_exit·분할·
        # 트레일링보다 선순위 — 컷오프 후엔 분할 말고 전량을 락해 오후 반납을 막는다.
        if self._tpl_enabled and self._tpl_min_pnl_pct < pnl_pct < self._tp2_pct:
            now_kst = (now or datetime.now(timezone.utc)) + timedelta(hours=9)
            if (now_kst.hour, now_kst.minute) >= (self._tpl_hour, self._tpl_minute):
                logger.info(
                    "데이트레이딩 시간 익절 마감",
                    stock_code=stock_code,
                    pnl=f"{pnl_pct:.2%}",
                    cutoff=f"{self._tpl_hour:02d}:{self._tpl_minute:02d}",
                    strategy="daytrading",
                )
                return DayExitSignal(
                    stock_code=stock_code,
                    reason="time_profit_lock",
                    current_price=current_price,
                    target_price=current_price,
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
        # Direct: pnl 이 분할 임계 도달 (기존 동작 유지).
        # Latched: max_pnl 이 분할 임계 도달 후 retracement — 짧은 spike 가 tick eval
        #   사이에 묻혀 direct 가 미발동 됐어도 다음 eval 에서 잡음 (운영 데이터 #9 방어).
        #   현재 pnl 이 양수 영역(>0%) 으로 남아 있어야 latched 발동 — 손실권으로 떨어진
        #   상태에서 굳이 partial 매도하지 않도록 보호. full_tp 임계 이상이면 다음 분기.
        # 단, 한 번에 전량 익절(_tp2_pct) 임계까지 도달했으면 분할 건너뛰고 full_tp 직행.
        if not self._is_partial_done(stock_code) and pnl_pct < self._tp2_pct:
            direct = self._tp1_pct <= pnl_pct
            latched = max_pnl_pct >= self._tp1_pct and pnl_pct > 0
            if (direct or latched) and has_net_profit(buy_price, current_price, quantity=1):
                self._mark_partial_done(stock_code)
                trigger = "direct" if direct else "latched"
                logger.info(
                    "데이트레이딩 1차 익절",
                    stock_code=stock_code,
                    pnl=f"{pnl_pct:.2%}",
                    max_pnl=f"{max_pnl_pct:.2%}",
                    trigger=trigger,
                    strategy="daytrading",
                )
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

        # 5-b. 트레일링 익절(되밀림 보호) — 고점(max_pnl_pct)이 activation 이상 도달했고
        # 그 고점에서 drop 이상 되밀렸으면 잔량 전량 청산. activation(기본 +2.5%)이 분할
        # 임계와 같아 보통 분할 후 잔량에 작용하며, 익절선(+4.5%) 도달 전 되밀려 손실로
        # 가는 중간 승자를 구제한다. SL/full_tp 보다 후순위, post_partial(VWAP)보다 선순위.
        if (
            self._trail_enabled
            and max_pnl_pct >= self._trail_activation_pct
            and (max_pnl_pct - pnl_pct) >= self._trail_drop_pct
        ):
            logger.info(
                "데이트레이딩 트레일링 익절",
                stock_code=stock_code,
                pnl=f"{pnl_pct:.2%}",
                peak=f"{max_pnl_pct:.2%}",
                strategy="daytrading",
            )
            return DayExitSignal(
                stock_code=stock_code,
                reason="trailing_stop",
                current_price=current_price,
                target_price=current_price,
            )

        # 6. 분할 익절 후 잔량 청산 — VWAP 이탈 또는 3봉 저점 이탈 + 연속 2분봉 확인.
        # 기존엔 즉시 발동 → 일시 dip 에서 잔여를 너무 일찍 cut. main vwap_exit 와 동일한
        # 분 단위 confirm 정책으로 통일해 #8 같은 케이스 (잔여 후 추가 모멘텀 잡기) 방어.
        if self._is_partial_done(stock_code):
            below_vwap = intraday_vwap > 0 and current_price < intraday_vwap
            recent_low = self._recent_lows.get(stock_code)
            below_low = recent_low is not None and current_price < recent_low
            if below_vwap or below_low:
                current_minute = now_eval.replace(second=0, microsecond=0)
                last_minute = self._last_post_partial_minute.get(stock_code)
                if last_minute != current_minute:
                    pp_count = self._post_partial_confirm_count.get(stock_code, 0) + 1
                    self._post_partial_confirm_count[stock_code] = pp_count
                    self._last_post_partial_minute[stock_code] = current_minute
                else:
                    pp_count = self._post_partial_confirm_count.get(stock_code, 0)
                if pp_count >= self._post_partial_confirm_required:
                    target = intraday_vwap if below_vwap else (recent_low or current_price)
                    logger.info(
                        "분할 후 잔량 청산 (확인봉 충족)",
                        stock_code=stock_code,
                        below_vwap=below_vwap,
                        below_low=below_low,
                        confirm_count=pp_count,
                        strategy="daytrading",
                    )
                    return DayExitSignal(
                        stock_code=stock_code,
                        reason="post_partial_exit",
                        current_price=current_price,
                        target_price=target,
                    )
            else:
                # VWAP+저점 위로 복귀 → 카운트 리셋
                self._post_partial_confirm_count[stock_code] = 0
                self._last_post_partial_minute.pop(stock_code, None)

        return None

    def clear(self, stock_code: str) -> None:
        self._clear_state(stock_code)
        self._entry_prices.pop(stock_code, None)
        self._recent_lows.pop(stock_code, None)
        self._vwap_exit_confirm_count.pop(stock_code, None)
        self._last_confirm_minute.pop(stock_code, None)
        self._max_pnl_pct.pop(stock_code, None)
        self._post_partial_confirm_count.pop(stock_code, None)
        self._last_post_partial_minute.pop(stock_code, None)

    def reset_daily(self) -> None:
        self._entry_times.clear()
        self._entry_prices.clear()
        self._partial_done.clear()
        self._recent_lows.clear()
        self._vwap_exit_confirm_count.clear()
        self._last_confirm_minute.clear()
        self._max_pnl_pct.clear()
        self._post_partial_confirm_count.clear()
        self._last_post_partial_minute.clear()
