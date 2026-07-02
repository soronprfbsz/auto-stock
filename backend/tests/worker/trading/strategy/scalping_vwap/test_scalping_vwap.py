"""스캘핑(VWAP) 전략 — 엔진 식별 + seed config 계약 + 진입 파라미터 와이어링 테스트.

AND 진입의 틱 단위 동작은 _shared/tick/test_tick_evaluator_entry_mode.py(TestRangeAndVwapEntry)
에서 검증하므로, 여기서는 seed 가 의도한 진입/청산 파라미터를 갖는지(계약)와 그 값이
평가기에 그대로 주입되는지(와이어링)를 검증한다.
"""

from app.common.seeds import SEED_CONFIGS
from app.worker.trading.strategy._shared.tick.tick_evaluator import TickEventEvaluator
from app.worker.trading.strategy.scalping_vwap.engine import ScalpingVwapEngine


def _seed() -> dict:
    return next(s for s in SEED_CONFIGS if s["name"] == "scalping_vwap_strategy")


class TestEngineIdentity:
    def test_default_strategy_type(self):
        assert ScalpingVwapEngine.DEFAULT_STRATEGY_TYPE == "scalping_vwap"


class TestSeedContract:
    def test_active_and_capital(self):
        s = _seed()
        # 2026-07-02 기본 비활성화 (real 누적 -218,224·건당 -0.41%, 음의 엣지 불변)
        assert s["is_active"] is False
        assert s["display_name"] == "스캘핑(VWAP)"
        assert s["config"]["strategy_type"] == "scalping_vwap"
        assert s["config"]["capital_allocation_pct"] == 0.0
        assert s["config"]["risk"]["daily_max_loss_rate"] == -0.10

    def test_entry_is_range_and_vwap(self):
        ts = _seed()["config"]["tick_screening"]
        assert ts["entry_mode"] == "range_and_vwap"
        assert ts["range_bottom_threshold"] == 0.4  # 2026-06-16 0.25→0.4 (vwap 조이기로 잃는 진입량 보전)
        # 2026-06-16 vwap_gap -0.005→-0.008: cf 운영점 단조개선(실트리거 51%→63%·shadow 53%→58%)
        assert ts["vwap_max_gap_pct"] == -0.008
        assert ts["max_entry_hhmm"] == 1100  # hour<=10 → 11:00 진입 차단
        assert ts["max_change_pct"] == 12.0
        # 2026-06-17 bounce-confirmation: 신호 즉시진입 대신 저점+0.5% 회복 확인 후 진입(칼날 회피)
        assert ts["bounce_confirm_pct"] == 0.005
        assert ts["bounce_confirm_window_sec"] == 120

    def test_exit_is_5min_hold_disaster_sl(self):
        tx = _seed()["config"]["tick_exit"]
        for sig in ("range_bottom_entry", "vwap_reversion_entry", "tick_impulse"):
            assert tx[sig]["timeout"] == 300  # 5분 보유
            assert tx[sig]["sl"] == -0.02  # 재난 SL −2%
            assert tx[sig]["tp"] >= 9.0  # 조기 TP 사실상 미발동
        # no_momentum/be_plus 비활성. 트레일링은 익절 보호용으로 활성(2026-06-01):
        # 고점 +1.5% 도달 후 1.0% 되밀리면 청산해 +2%→-2% 반락 휩쏘 차단.
        assert tx["no_momentum_sec"] > 300
        assert tx["be_plus_sec"] > 300
        assert tx["trailing_stop_activation_pct"] == 0.015
        assert tx["trailing_stop_drop_pct"] == 0.01


class TestSeedDrivesEntry:
    """seed 의 tick_screening 진입 파라미터를 평가기에 주입하면 range_and_vwap 모드가 설정된다."""

    def test_configure_from_seed(self):
        ts = _seed()["config"]["tick_screening"]
        ev = TickEventEvaluator()
        ev.configure_screening(
            entry_mode=ts["entry_mode"],
            vwap_max_gap_pct=ts["vwap_max_gap_pct"],
            range_bottom_threshold=ts["range_bottom_threshold"],
            max_entry_hhmm=ts["max_entry_hhmm"],
        )
        assert ev._entry_mode == "range_and_vwap"
        assert ev._vwap_max_gap_pct == -0.008
        assert ev._range_bottom_threshold == 0.4
        assert ev._max_entry_hhmm == 1100
