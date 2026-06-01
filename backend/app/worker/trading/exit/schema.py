"""공통 exit_rules JSON 스키마 (Pydantic v2)

모든 전략의 매도/청산 설정을 하나의 구조로 표현한다.
각 전략은 필요한 규칙만 enabled=True로 켜고, 나머지는 비활성 상태로 둔다.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class StopLossConfig(BaseModel):
    """손절 설정"""

    is_enabled: bool = True
    mode: str = "fixed"  # fixed | atr
    pct: float = Field(default=-0.05, description="고정 손절 비율 (음수)")
    atr_multiplier: float = Field(default=1.5, description="ATR 배수")
    min_pct: float = Field(default=0.0, description="ATR 손절 최소 비율 (예: -0.01)")
    max_pct: float = Field(default=0.0, description="ATR 손절 최대 비율 (예: -0.03)")


class TakeProfitConfig(BaseModel):
    """익절 설정"""

    is_enabled: bool = True
    mode: str = "fixed"  # fixed | atr
    pct: float = Field(default=0.05, description="고정 익절 비율 (양수)")
    atr_multiplier: float = Field(default=2.0, description="ATR 배수")


class PartialLevel(BaseModel):
    """분할 익절 단계"""

    pct: float = Field(description="목표 수익률")
    sell_ratio: float = Field(description="매도 비율 (0~1)")


class PartialTakeProfitConfig(BaseModel):
    """분할 익절 설정"""

    is_enabled: bool = False
    levels: list[PartialLevel] = Field(default_factory=list)


class TrailingStopConfig(BaseModel):
    """트레일링 스탑 설정"""

    is_enabled: bool = False
    mode: Literal["atr", "fixed_pct"] = Field(
        default="atr", description="트레일 계산 모드: atr(고점-ATR×mult) 또는 fixed_pct(고점×(1+pct))"
    )
    atr_multiplier: float = Field(default=2.5, description="ATR 배수 (mode=atr)")
    pct: float | None = Field(default=None, description="고점 대비 트레일 비율, 음수 (mode=fixed_pct)")
    activation_pct: float = Field(
        default=0.0,
        description="트레일링 활성화 임계 (진입 후 최고 수익률이 이 값 이상 도달해야 발동, 양수). 0=비활성",
    )
    drop_pct: float = Field(
        default=0.0,
        description="고점 대비 되밀림 임계 (고점에서 이만큼 되밀리면 청산, 양수). 0=비활성",
    )
    is_activate_after_partial: bool = Field(default=True, description="분할 익절 후에만 활성화")
    activate_after_partial: bool = Field(
        default=False,
        description="분할 익절 완료 후에만 트레일링 발동",
    )
    remaining_ratio: float = Field(
        default=1.0,
        description="트레일링 발동 시 청산할 잔여 비율 (원래 수량 대비)",
    )


class MaxHoldConfig(BaseModel):
    """최대 보유 기간 설정"""

    is_enabled: bool = False
    mode: str = "days"  # days | minutes
    value: int = Field(default=10, description="보유 기간 (일 또는 분)")


class NoReactionConfig(BaseModel):
    """무반응 청산 설정 (스윙 전용)"""

    is_enabled: bool = False
    days: int = Field(default=3, description="무반응 판정 일수")
    min_profit_pct: float = Field(default=0.01, description="이 수익률 미만이면 무반응 판정")


class FastFailConfig(BaseModel):
    """빠른 실패 설정 (데이트레이딩 전용)"""

    is_enabled: bool = False
    minutes: int = Field(default=3, description="판정 시간 (분)")
    threshold_pct: float = Field(default=0.0, description="이 수익률 이하면 실패 (0 = 매수가)")


class BreakevenExitConfig(BaseModel):
    """손익분기 매도 설정 (스캘핑 전용)

    보유 시간이 trigger_minutes를 초과하면 목표가를
    손익분기점(수수료+세금 포함)으로 하향하여 손해 없이 청산한다.
    """

    is_enabled: bool = False
    trigger_minutes: int = Field(default=10, description="발동까지 경과 시간 (분)")


class ForceExitConfig(BaseModel):
    """시간 강제 청산 설정 (종가/돌파/눌림목 전용)"""

    is_enabled: bool = False
    hour: int = Field(default=10, description="청산 시각 (시)")
    minute: int = Field(default=0, description="청산 시각 (분)")


class TimeProfitLockConfig(BaseModel):
    """장중 시간 기반 익절 마감 (데이트레이딩 전용)

    hour:minute(KST) 이후, 수익 중(pnl > min_pnl_pct)인 포지션을 전량 청산한다.
    오전~정오 고점을 오후에 반납(give-back)하는 패턴을 막아 수익을 확정한다.
    진입 차단(blackout) 시각과 대칭으로 동작. 손실 포지션은 손대지 않는다
    (min_pnl_pct >= 0 가드). 손절·전량익절(+4.5%)이 우선순위가 더 높다.
    """

    is_enabled: bool = False
    hour: int = Field(default=14, description="익절 마감 시작 시각 (시, KST)")
    minute: int = Field(default=0, description="익절 마감 시작 시각 (분, KST)")
    min_pnl_pct: float = Field(default=0.0, description="이 수익률 초과일 때만 청산 (0 = 양수면 청산)")


class ExitRulesConfig(BaseModel):
    """전략 공통 매도 규칙 설정

    모든 전략이 동일한 구조를 사용하되, 각자 필요한 규칙만 활성화한다.
    custom 필드로 전략 고유 조건(VWAP 이탈, RSI 임계값 등)을 확장할 수 있다.
    """

    stop_loss: StopLossConfig = Field(default_factory=StopLossConfig)
    take_profit: TakeProfitConfig = Field(default_factory=TakeProfitConfig)
    partial_take_profit: PartialTakeProfitConfig = Field(default_factory=PartialTakeProfitConfig)
    trailing_stop: TrailingStopConfig = Field(default_factory=TrailingStopConfig)
    max_hold: MaxHoldConfig = Field(default_factory=MaxHoldConfig)
    no_reaction: NoReactionConfig = Field(default_factory=NoReactionConfig)
    fast_fail: FastFailConfig = Field(default_factory=FastFailConfig)
    breakeven_exit: BreakevenExitConfig = Field(default_factory=BreakevenExitConfig)
    force_exit: ForceExitConfig = Field(default_factory=ForceExitConfig)
    time_profit_lock: TimeProfitLockConfig = Field(default_factory=TimeProfitLockConfig)
    custom: dict = Field(default_factory=dict)
