"""틱 기반 스캘핑 — 신호별 차등 exit 규칙."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.common.market.ticksize import krx_tick_size


@dataclass(slots=True)
class TickExitSignal:
    stock_code: str
    reason: str
    current_price: float
    target_price: float
    sell_ratio: float = 1.0


@dataclass(slots=True)
class _EntryState:
    signal_type: str
    buy_price: float
    entry_time: datetime
    timeout_sec: float
    tp_pct: float
    sl_pct: float
    no_momentum_sec: float
    no_momentum_min_loss_pct: float
    # trailing stop 용 진입 후 최고 수익률 (check_exit 호출마다 갱신)
    peak_pnl_pct: float = 0.0


_SIGNAL_EXIT_PARAMS: dict[str, dict] = {
    # 마하세븐 정렬 (A안): 왕복 비용 약 0.3% (수수료 ~0.06% + 거래세 0.18% + 슬리피지
    # ~0.1%) 반영해 Net BE 승률 45% 수준으로 재조정. 모든 신호 R:R 2:1 유지.
    # 마하세븐 원칙 "단기 -1~2%에서 손절, 먹으면 튀어라" 에 맞춰 체결/거래량/구간하단
    # 은 -0.9~-1.0% 까지 노이즈 인내 허용. min_exec_strength=120 진입 필터와 결합해
    # 진입 빈도는 낮아도 개별 포지션 체류 기회를 넓힌다.
    # timeout: 운영 데이터(2026-04-30~05-04)에서 timeout 직후 5분 내 +2~3.86% 추가
    # 상승 케이스 다수 → 보수 120→180s, 공격 180→240s 로 모멘텀 시작 직전 cut 차단.
    # timeout 은 항상 no_momentum_sec 보다 길어야 no_momentum 이 실효성 있음.
    # 신호별 차등 no_momentum 도입(2026-05-08) 에 맞춰 timeout 도 30s 버퍼로 확장:
    # - orderbook_imbalance / range_bottom_entry: 180 → 210 / 270 (no_mom 180 / 240 + 30)
    # - volume_spike: 240 → 270 (no_mom 240 + 30). tick_impulse 는 no_mom 150 < timeout 240 라 유지.
    "orderbook_imbalance": {"timeout_sec": 210, "tp_pct": 0.012, "sl_pct": -0.006},
    "strength_surge": {"timeout_sec": 180, "tp_pct": 0.012, "sl_pct": -0.006},
    "range_bottom_entry": {"timeout_sec": 270, "tp_pct": 0.018, "sl_pct": -0.009},  # 1.1→1.8, -0.4→-0.9
    # 2026-05-15 14일 trade 분석: TP 2% 도달 13%(3/23), SL 39%(9/23). gross 1%/-1% 시 net 비용
    # 0.3% 반영하면 R:R 0.54로 비대칭. 다른 보수 신호와 동일하게 1.2%/-0.6% 로 정렬 → R:R gross 2:1, net 1.0.
    "tick_impulse": {"timeout_sec": 240, "tp_pct": 0.012, "sl_pct": -0.006},
    "volume_spike": {"timeout_sec": 270, "tp_pct": 0.020, "sl_pct": -0.010},  # 1.4→2.0, -0.7→-1.0
}
# 신호별 no_momentum 차등화 (마하세븐 부분 채택).
# 추세 신호(tick_impulse, strength_surge): 빠른 손절 — 모멘텀 깨지면 즉시 컷
# 역추세/반등 신호(range_bottom_entry, volume_spike): 시간 여유 — 평균회귀에 인내 필요
# orderbook_imbalance: 중간 — 호가 불균형은 짧지만 펀더멘털은 약함
# 5/8 09:25~09:38 4건 분석에서 range_bottom_entry 계열 5초~2.5분 손절 대부분이
# 1~5분 내 회복했음 → 역추세 신호는 시간/임계 모두 완화 필요.
_SIGNAL_NO_MOMENTUM: dict[str, dict] = {
    # 2026-05-15 분석: no_momentum 청산 9건 모두 손실 마감(평균 -0.41%). 임계값 -0.2%가 너무 빡빡 →
    # tick_impulse/strength_surge 의 -0.002 → -0.005 로 완화. timeout 으로 흘러 손실 축소.
    "orderbook_imbalance": {"sec": 180, "min_loss_pct": -0.003},
    "strength_surge": {"sec": 150, "min_loss_pct": -0.005},
    "range_bottom_entry": {"sec": 240, "min_loss_pct": -0.004},
    "tick_impulse": {"sec": 150, "min_loss_pct": -0.005},
    "volume_spike": {"sec": 240, "min_loss_pct": -0.004},
}
# momentum_breakout 자동 등록 등 _SIGNAL_EXIT_PARAMS에 없는 신호의 fallback.
# 운영 데이터(2026-04-30~05-04)에서 default TP=+1.0% 적용 trade가 +0.82~+0.95%에 cut되고
# 5분 내 +1.65~+2.48% 까지 상승한 케이스 다수 → 보수신호와 동일한 +1.2%/-0.6%로 정렬.
# timeout 도 보수신호와 동일하게 120→180s.
_DEFAULT_PARAMS = {"timeout_sec": 180, "tp_pct": 0.012, "sl_pct": -0.006}


class TickExitRules:
    def __init__(
        self,
        signal_params: dict[str, dict] | None = None,
        no_momentum_sec: float = 150.0,
        # 2026-05-15 분석: -0.2% 임계는 빠르게 컷되어 모든 9건이 손실 마감. -0.5% 로 완화.
        no_momentum_min_loss_pct: float = -0.005,
        min_sl_ticks: int = 3,
        be_plus_sec: float = 90.0,
        be_plus_pct: float = 0.008,
        min_hold_floor_sec: float = 30.0,
        trailing_stop_activation_pct: float = 0.0,
        trailing_stop_drop_pct: float = 0.0,
        trailing_stop_min_floor_pct: float = 0.0,
    ) -> None:
        self._entries: dict[str, _EntryState] = {}
        # DB 설정으로 override 가능. 없으면 모듈 상수 사용.
        self._signal_params = signal_params or _SIGNAL_EXIT_PARAMS
        # 미등록 신호(orphan 재등록의 momentum_breakout 등) fallback.
        # config 가 signal_params 를 주입하면 그 중 가장 보수적인 값으로 갱신한다
        # (configure / 아래 _derive_default_params). config 없으면 모듈 _DEFAULT_PARAMS.
        self._default_params = self._derive_default_params(signal_params)
        self._no_momentum_sec = no_momentum_sec
        # 모멘텀 소멸 판정 손실 임계 (예: -0.002 = -0.2% 이하여야 발동).
        # pnl=0 근처에서 즉시 청산해 수익 기회를 놓치는 것을 방지.
        self._no_momentum_min_loss_pct = no_momentum_min_loss_pct
        # DB config(tick_exit)가 글로벌 no_momentum 을 명시 주입했는지.
        # True 면 register_entry 가 per-signal 모듈 기본값(_SIGNAL_NO_MOMENTUM)을
        # 무시하고 글로벌 값을 모든 신호에 적용한다 — scalping_vwap 의 no_momentum
        # 비활성(=999999s) 의도를 per-signal 기본값(range_bottom_entry 240s 등)이
        # 가로채던 버그 방지(2026-05-28~29 실거래). False(생성자 기본값만)면 기존
        # per-signal 차등을 그대로 유지.
        self._no_momentum_overridden = False
        # 시간 기반 청산(no_momentum / timeout) 최소 보유 시간.
        # 진입 직후 호가 노이즈로 elapsed 계산이 과거 기준이 되거나 (ex. 고아 holding
        # 재등록 race) 신호 측정 잡음으로 즉시 손절되는 케이스 방지.
        # SL/TP 는 elapsed 무관하게 즉발 — 가격 사실(실제 손실/이익)이 우선.
        self._min_hold_floor_sec = max(0.0, float(min_hold_floor_sec))
        # 호가단위 기반 SL 최소 여유. 저가주에서 설정 SL이 1~2틱에 불과해
        # 노이즈에 쉽게 튕기는 문제 방지 (예: 2,280원 -0.5% = 2.3틱).
        # effective_sl = min(configured_sl, -min_sl_ticks × tick / price)
        self._min_sl_ticks = max(0, int(min_sl_ticks))
        # 마하세븐 "먹으면 튀어라" — time-based BE+ 익절.
        # be_plus_sec 경과 + pnl >= be_plus_pct 이면 tp 도달 안 했어도 즉시 익절.
        # 운영 데이터(2026-05) 분석: BE+ 0.5% 임계가 +0.41~0.47% 의 작은 수익에서
        # 끊어 청산 후 5분 내 +1.6~2.2% 추가 상승을 놓치는 패턴 다수 → 0.8% 로 상향
        # 해 의미 있는 +0.8%↑ 수익에서만 발동. tp(+1.2~2.0%) 까지의 중간 구간 확보.
        self._be_plus_sec = be_plus_sec
        self._be_plus_pct = be_plus_pct
        # trailing stop: 진입가 대비 peak 수익률이 activation_pct 이상이 된 적이 있고,
        # 그 peak 에서 drop_pct 이상 되돌렸으면 청산. BE+ 보다 한 단계 위의 익절 보호.
        # activation_pct=0 이면 비활성 (기본).
        self._trailing_stop_activation_pct = max(0.0, float(trailing_stop_activation_pct))
        self._trailing_stop_drop_pct = max(0.0, float(trailing_stop_drop_pct))
        # trailing 손익분기 하한: 되밀린 현재가의 pnl 이 이 값 미만이면 trailing 청산을
        # 건너뛴다(재난 SL/timeout 에 위임). 노이즈 1틱 급락(오버슈트)으로 수수료
        # 손해를 확정하는 것을 방지(2026-06-16 004310: peak +1.71% → 1틱 7620(+0.13%)
        # 청산, 다음 틱 7670 반등). 0.0 이면 비활성(가드 없음 — 기존 동작). 왕복비용
        # ~0.21%(수수료 0.03%+거래세 0.18%)+슬리피지 위로 두면 trailing 이 손실 미확정.
        self._trailing_stop_min_floor_pct = max(0.0, float(trailing_stop_min_floor_pct))

    @staticmethod
    def _derive_default_params(signal_params: dict[str, dict] | None) -> dict:
        """미등록 신호(orphan 재등록 등) fallback 파라미터를 config 신호들에서 도출.

        orphan(엔진 재시작으로 원래 신호를 잃은 holding)은 어떤 신호였는지 알 수 없으므로
        가장 보수적인 값 — 가장 넓은 SL(min sl_pct)·가장 긴 timeout(max timeout_sec)·
        가장 높은 TP(max tp_pct) — 을 적용해 config 의도보다 타이트하게 손절/타임아웃
        되지 않게 한다(2026-05-29 034220 -0.6% 손절·395160 180s timeout 버그 방지).
        config 미주입(None)이면 모듈 _DEFAULT_PARAMS 그대로.
        """
        if not signal_params:
            return dict(_DEFAULT_PARAMS)
        sls = [p.get("sl_pct", _DEFAULT_PARAMS["sl_pct"]) for p in signal_params.values()]
        tps = [p.get("tp_pct", _DEFAULT_PARAMS["tp_pct"]) for p in signal_params.values()]
        tos = [p.get("timeout_sec", _DEFAULT_PARAMS["timeout_sec"]) for p in signal_params.values()]
        return {"sl_pct": min(sls), "tp_pct": max(tps), "timeout_sec": max(tos)}

    def configure(
        self,
        signal_params: dict[str, dict] | None = None,
        no_momentum_sec: float | None = None,
        no_momentum_min_loss_pct: float | None = None,
        min_sl_ticks: int | None = None,
        be_plus_sec: float | None = None,
        be_plus_pct: float | None = None,
        min_hold_floor_sec: float | None = None,
        trailing_stop_activation_pct: float | None = None,
        trailing_stop_drop_pct: float | None = None,
        trailing_stop_min_floor_pct: float | None = None,
    ) -> None:
        """DB 설정 런타임 주입. 부분 업데이트 지원."""
        if signal_params:
            self._signal_params = signal_params
            # orphan 재등록 fallback 도 config 의 가장 보수적 값으로 갱신.
            self._default_params = self._derive_default_params(signal_params)
        if no_momentum_sec is not None:
            self._no_momentum_sec = float(no_momentum_sec)
            self._no_momentum_overridden = True
        if no_momentum_min_loss_pct is not None:
            self._no_momentum_min_loss_pct = float(no_momentum_min_loss_pct)
            self._no_momentum_overridden = True
        if min_sl_ticks is not None:
            self._min_sl_ticks = max(0, int(min_sl_ticks))
        if be_plus_sec is not None:
            self._be_plus_sec = float(be_plus_sec)
        if be_plus_pct is not None:
            self._be_plus_pct = float(be_plus_pct)
        if min_hold_floor_sec is not None:
            self._min_hold_floor_sec = max(0.0, float(min_hold_floor_sec))
        if trailing_stop_activation_pct is not None:
            self._trailing_stop_activation_pct = max(0.0, float(trailing_stop_activation_pct))
        if trailing_stop_drop_pct is not None:
            self._trailing_stop_drop_pct = max(0.0, float(trailing_stop_drop_pct))
        if trailing_stop_min_floor_pct is not None:
            self._trailing_stop_min_floor_pct = max(0.0, float(trailing_stop_min_floor_pct))

    def _effective_sl_pct(self, buy_price: float, configured_sl_pct: float) -> float:
        """설정 SL과 호가단위 최소 여유 중 더 느슨한 쪽(더 음수) 반환.

        저가주: tick size가 SL %에 비해 커서 자동 완화됨.
        고가주: tick size 작아 configured_sl_pct 그대로 적용.
        """
        if buy_price <= 0 or self._min_sl_ticks <= 0:
            return configured_sl_pct
        tick = krx_tick_size(buy_price)
        tick_based_sl = -(self._min_sl_ticks * tick) / buy_price
        return min(configured_sl_pct, tick_based_sl)

    def register_entry(self, stock_code: str, primary_signal: str, buy_price: float, entry_time: datetime) -> None:
        # 미등록 신호(orphan 재등록의 momentum_breakout 등)는 self._default_params 사용.
        # config 주입 시 가장 보수적 값으로 갱신돼 있어, 재시작 orphan 이 config 의도보다
        # 타이트하게 손절/타임아웃되지 않는다(모듈 _DEFAULT_PARAMS -0.6%/180s 가로채기 방지).
        params = self._signal_params.get(primary_signal, self._default_params)
        # no_momentum 임계 결정:
        # - config 가 글로벌 값을 명시 주입(configure) 했으면 모든 신호에 그 값 적용.
        #   (scalping_vwap: no_momentum_sec=999999 비활성을 per-signal 기본값이 가로채지 못하게)
        # - 아니면 기존 per-signal 차등(_SIGNAL_NO_MOMENTUM), 미등록 신호는 클래스 default.
        if self._no_momentum_overridden:
            nm = {"sec": self._no_momentum_sec, "min_loss_pct": self._no_momentum_min_loss_pct}
        else:
            nm = _SIGNAL_NO_MOMENTUM.get(
                primary_signal,
                {"sec": self._no_momentum_sec, "min_loss_pct": self._no_momentum_min_loss_pct},
            )
        self._entries[stock_code] = _EntryState(
            signal_type=primary_signal,
            buy_price=buy_price,
            entry_time=entry_time,
            no_momentum_sec=float(nm["sec"]),
            no_momentum_min_loss_pct=float(nm["min_loss_pct"]),
            **params,
        )

    def unregister(self, stock_code: str) -> None:
        self._entries.pop(stock_code, None)

    def has_entry(self, stock_code: str) -> bool:
        return stock_code in self._entries

    def update_entry_price(self, stock_code: str, new_buy_price: float) -> bool:
        """기존 entry 의 buy_price 를 새 값으로 갱신 (unconfirmed→filled 승격 등).

        unconfirmed 매수는 register_entry 시 event.price 로 등록되는데, 이후 KIS
        잔고 sync 가 holding.average_buy_price 를 실 체결가로 보정해도 tick_exit_rules
        의 buy_price 는 그대로라 SL/TP %가 어긋남. 0.1% 이상 차이가 나면 갱신.
        Returns: 실제 갱신했으면 True.
        """
        state = self._entries.get(stock_code)
        if state is None or new_buy_price <= 0 or state.buy_price <= 0:
            return False
        if abs(new_buy_price - state.buy_price) / state.buy_price < 0.001:
            return False
        state.buy_price = new_buy_price
        return True

    def check_exit(self, stock_code: str, current_price: float, now: datetime | None = None) -> TickExitSignal | None:
        state = self._entries.get(stock_code)
        if state is None:
            return None
        if now is None:
            from app.common.market.timezone import KST

            now = datetime.now(KST)

        pnl_pct = (current_price - state.buy_price) / state.buy_price if state.buy_price > 0 else 0.0
        elapsed = (now - state.entry_time).total_seconds()
        if pnl_pct > state.peak_pnl_pct:
            state.peak_pnl_pct = pnl_pct

        # 호가단위 기반 최소 여유 적용 — 저가주 노이즈 튕김 방지
        effective_sl_pct = self._effective_sl_pct(state.buy_price, state.sl_pct)
        if pnl_pct <= effective_sl_pct:
            return TickExitSignal(
                stock_code=stock_code,
                reason="tick_stop_loss",
                current_price=current_price,
                target_price=state.buy_price * (1 + effective_sl_pct),
            )

        if pnl_pct > state.tp_pct:
            return TickExitSignal(
                stock_code=stock_code,
                reason="tick_take_profit",
                current_price=current_price,
                target_price=state.buy_price * (1 + state.tp_pct),
            )

        # Trailing stop — peak 수익률이 activation_pct 이상 도달했으면, 그 peak 에서
        # drop_pct 이상 되돌릴 때 청산. BE+ 보다 더 큰 수익 영역에서 발동해 추세
        # 추격(let winners run) 후 반전 지점에서 확정한다. min_hold_floor 적용.
        # min_floor: 되밀린 현재가의 pnl 이 손익분기 하한 미만이면 trailing 청산을
        # 건너뛴다(0.0 이면 가드 비활성 = 기존 동작). 1틱 오버슈트로 수수료 손해를
        # 확정하지 않고 재난 SL/timeout 에 위임 — trailing 은 "이익 보호"용이므로
        # 보호할 이익이 사라졌으면 손실을 확정하지 않는다.
        if (
            self._trailing_stop_activation_pct > 0
            and self._trailing_stop_drop_pct > 0
            and elapsed >= self._min_hold_floor_sec
            and state.peak_pnl_pct >= self._trailing_stop_activation_pct
            and (state.peak_pnl_pct - pnl_pct) >= self._trailing_stop_drop_pct
            and (self._trailing_stop_min_floor_pct <= 0.0 or pnl_pct >= self._trailing_stop_min_floor_pct)
        ):
            return TickExitSignal(
                stock_code=stock_code,
                reason="tick_trailing_stop",
                current_price=current_price,
                target_price=current_price,
            )

        # Time-based BE+ 익절 (마하세븐: "먹으면 튀어라")
        # be_plus_sec 경과 + pnl >= be_plus_pct 이면 tp 미도달이라도 즉시 익절.
        # tp 라인이 모멘텀 평균보다 멀어 timeout 으로 끝나는 케이스가 양수 영역에서
        # 자주 발생 → 수수료 흡수 후 +α 에서 확정해 expectancy 를 끌어올린다.
        if elapsed >= self._be_plus_sec and pnl_pct >= self._be_plus_pct:
            return TickExitSignal(
                stock_code=stock_code,
                reason="tick_be_plus_exit",
                current_price=current_price,
                target_price=current_price,
            )

        # min_hold_floor 미만은 시간 기반 청산 차단 — SL/TP 는 위에서 이미 처리됨.
        # 진입 직후 elapsed 계산 오류(고아 holding 재등록 race 등) 또는 호가 노이즈로
        # 인한 즉시 손절 방지. 가격 사실(SL/TP) 은 막지 않는다.
        if elapsed < self._min_hold_floor_sec:
            return None

        # 모멘텀 소멸 조기 탈출 (마하세븐: 1~2분 상승 못하면 손절)
        # N초 경과 + 손실이 min_loss_pct 이하로 확대됐을 때만 발동.
        # pnl=0 근처에서는 반등 여지가 있으므로 timeout까지 대기한다 (수익 기회 보존).
        # 임계는 신호별 차등(state.no_momentum_*) — 추세 신호는 빠른 손절,
        # 역추세/반등 신호는 평균회귀 인내를 위해 시간/손실 임계 완화.
        if elapsed >= state.no_momentum_sec and pnl_pct <= state.no_momentum_min_loss_pct:
            return TickExitSignal(
                stock_code=stock_code,
                reason="tick_no_momentum",
                current_price=current_price,
                target_price=current_price,
            )

        if elapsed >= state.timeout_sec:
            return TickExitSignal(
                stock_code=stock_code, reason="tick_time_exit", current_price=current_price, target_price=current_price
            )

        return None

    def reset_daily(self) -> None:
        self._entries.clear()
