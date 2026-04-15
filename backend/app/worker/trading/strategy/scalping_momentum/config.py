"""scalping_momentum 전략 설정 (Pydantic v2).

seeds.py 의 dict 를 강타입 모델로 변환한다. from_dict() 는 누락 필드에 대해
명시적 검증 에러를 발생시켜 엔진 시작 시점에 설정 오류를 조기에 잡는다.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.worker.trading.exit.schema import ExitRulesConfig


class PositionSizingConfig(BaseModel):
    """포지션 사이징 — PM G1 로 실제 사용은 max_ratio 고정."""

    min_ratio: float = 0.25
    base_ratio: float = 0.35
    max_ratio: float = 0.50
    tier_max_threshold: int = 80
    tier_base_threshold: int = 50


class RiskConfig(BaseModel):
    max_concurrent_holdings: int = 3
    forbid_same_sector: bool = False  # PM G3: 비활성


class EntryConfig(BaseModel):
    """EntryRuleEvaluator 임계값.

    sector_momentum_min_pct 가 None 이면 PM G3 로 섹터 모멘텀 평가를 스킵한다.
    """

    rsi_min: float = 50.0
    rsi_max: float = 70.0
    prev_close_gain_min_pct: float = 0.005
    prev_close_gain_max_pct: float = 0.05
    require_ma_alignment: bool = True
    require_above_vwap: bool = True
    require_breakout_high: bool = True
    breakout_lookback_days: int = 5
    candle_interval_min: int = 5
    require_bullish_close: bool = True
    sector_momentum_min_pct: float | None = None


class SessionConfig(BaseModel):
    """단일 세션 구간."""

    name: str
    start: str  # "HH:MM"
    end: str  # "HH:MM"
    volume_multiplier: float | None = None
    entry_allowed: bool = True


class EodExitConfig(BaseModel):
    hour: int = 15
    minute: int = 20


class DynamicFilterConfig(BaseModel):
    volume_ratio_min: float = 2.5
    price_vs_prev_close_min_pct: float = 0.005
    price_vs_prev_close_max_pct: float = 0.05
    require_ma_alignment: bool = True
    sector_momentum_min_pct: float | None = None  # PM G3: 비활성


class ScreenerConfig(BaseModel):
    universe_size: int = 300
    min_avg_trading_value_krw: int = 10_000_000_000
    exclude_flags: list[str] = Field(default_factory=lambda: ["managed", "halted", "spac", "preferred"])
    rescan_interval_sec: int = 60
    dynamic_filter: DynamicFilterConfig = Field(default_factory=DynamicFilterConfig)


class DailyRiskConfig(BaseModel):
    daily_loss_halt_pct: float = -0.02
    consecutive_losses_for_halt: int = 3
    next_day_size_reduction: float = 0.5
    weekly_loss_halt_pct: float = -0.05


class ScalpingMomentumConfig(BaseModel):
    """전략 전체 설정. seeds.py 의 config dict 로부터 from_dict 로 파싱한다."""

    strategy_type: str = "scalping_momentum"
    engine_type: str = "scalping_momentum"
    capital_allocation_pct: float = 0.075
    skip_ai: bool = True
    min_data_length: int = 20
    volume_lookback_bars: int = 20

    position_sizing: PositionSizingConfig = Field(default_factory=PositionSizingConfig)
    risk: RiskConfig = Field(default_factory=RiskConfig)
    entry: EntryConfig = Field(default_factory=EntryConfig)
    sessions: list[SessionConfig] = Field(default_factory=list)
    eod_force_exit: EodExitConfig = Field(default_factory=EodExitConfig)
    screener: ScreenerConfig = Field(default_factory=ScreenerConfig)
    exit_rules: ExitRulesConfig = Field(default_factory=ExitRulesConfig)
    daily_risk: DailyRiskConfig = Field(default_factory=DailyRiskConfig)

    @classmethod
    def from_dict(cls, data: dict) -> "ScalpingMomentumConfig":
        """seeds.py dict → ScalpingMomentumConfig.

        Pydantic validation 실패 시 ValidationError 를 그대로 전파.
        엔진은 start() 에서 잡아 off 시킨다.
        """
        return cls.model_validate(data)
