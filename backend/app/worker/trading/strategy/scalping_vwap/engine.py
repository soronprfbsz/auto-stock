"""스캘핑(VWAP) 엔진 — 오전 VWAP 회귀 5분 바운스.

공유 틱 레이어(TickEngine)를 strategy_type=scalping_vwap 로 사용하는 얇은 엔진.
진입/청산 동작은 모두 strategy_config(seed)로 주입된다:

  진입: entry_mode="range_and_vwap" — 오전(max_entry_hhmm) & 전일比 ≤12%(max_change_pct) &
        레인지 하단(range_bottom_threshold) AND 당일 VWAP 근처/이하(vwap_max_gap_pct).
  청산: 고정 300초(5분) 보유 + 재난 SL −2% (조기 TP/be_plus/trailing 없음).

근거: docs/strategy-research.md "오전 VWAP 회귀 5분 바운스"(백테스트 C1 net +0.34%),
ADR docs/adr/0001-shared-tick-layer.md.
"""

from app.worker.trading.strategy._shared.tick.engine import TickEngine


class ScalpingVwapEngine(TickEngine):
    """스캘핑(VWAP) 전략 엔진. 동작은 strategy_config로 주입되는 얇은 래퍼."""

    DEFAULT_STRATEGY_TYPE = "scalping_vwap"
