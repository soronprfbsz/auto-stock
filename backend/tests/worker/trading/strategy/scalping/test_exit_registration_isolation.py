"""TradingEngine._ensure_exit_registered 전략 간 격리 테스트.

배경: breakout 전략이 종가에 보유한 종목(평단 50,190)에 scalping이 장 초반 추가
매수(52,900)하면 holding.average_buy_price가 혼합 평단(51,816)이 된다. 매 틱마다
_ensure_exit_registered가 그 평단으로 scalping의 진입가를 덮어써서 tick_take_profit이
자기 진입가(52,900)가 아닌 평단(51,816) 기준으로 발동하던 버그(2026-05-27 396500).

수정: holding.strategy_type != 자기 전략이면 평단으로 update/register 하지 않는다.
scalping은 자기 진입가(register_entry 시점)만 신뢰한다.
"""

from datetime import datetime
from types import SimpleNamespace

from app.common.market.timezone import KST
from app.worker.trading.strategy.scalping.engine import TradingEngine
from app.worker.trading.strategy.scalping.tick_exit_rules import TickExitRules


def _make_engine(strategy_type: str = "scalping") -> TradingEngine:
    eng = TradingEngine.__new__(TradingEngine)
    eng._strategy_type = strategy_type
    eng._tick_exit_rules = TickExitRules()
    return eng


def _holding(stock_code: str, avg_price: float, strategy_type: str) -> SimpleNamespace:
    return SimpleNamespace(
        stock_code=stock_code,
        average_buy_price=avg_price,
        strategy_type=strategy_type,
    )


class TestExitRegistrationIsolation:
    def test_own_strategy_with_entry_updates_buy_price(self):
        """자기 전략 보유 + entry 존재 → 평단으로 보정 (unconfirmed→filled 정당한 보정)."""
        eng = _make_engine("scalping")
        eng._tick_exit_rules.register_entry("005930", "range_bottom_entry", 70000, datetime.now(KST))
        # 실 체결가 보정: 70,000 → 69,000 (1.4% 차이, 갱신 임계 0.1% 초과)
        holding = _holding("005930", 69000, "scalping")

        result = eng._ensure_exit_registered(holding)

        assert result is False  # 이미 등록됨
        assert eng._tick_exit_rules._entries["005930"].buy_price == 69000

    def test_own_strategy_orphan_registers(self):
        """자기 전략 보유 + entry 없음(고아) → momentum_breakout으로 재등록."""
        eng = _make_engine("scalping")
        holding = _holding("005930", 70000, "scalping")

        result = eng._ensure_exit_registered(holding)

        assert result is True
        assert eng._tick_exit_rules.has_entry("005930")
        assert eng._tick_exit_rules._entries["005930"].buy_price == 70000

    def test_other_strategy_with_entry_keeps_own_buy_price(self):
        """다른 전략 보유 + scalping entry 존재 → 평단으로 덮어쓰지 않음 (핵심 버그 fix).

        scalping이 52,900에 진입했는데 holding은 breakout 혼합 평단(51,816).
        buy_price는 52,900 그대로 유지되어야 tick TP/SL이 자기 진입가 기준으로 작동.
        """
        eng = _make_engine("scalping")
        eng._tick_exit_rules.register_entry("396500", "range_bottom_entry", 52900, datetime.now(KST))
        holding = _holding("396500", 51816, "breakout")

        result = eng._ensure_exit_registered(holding)

        assert result is False
        # 평단(51,816)으로 덮어쓰지 않고 자기 진입가(52,900) 유지
        assert eng._tick_exit_rules._entries["396500"].buy_price == 52900

    def test_other_strategy_orphan_not_registered(self):
        """다른 전략 보유 + scalping entry 없음 → 등록하지 않음 (남의 포지션 청산 방지)."""
        eng = _make_engine("scalping")
        holding = _holding("396500", 51816, "breakout")

        result = eng._ensure_exit_registered(holding)

        assert result is False
        assert not eng._tick_exit_rules.has_entry("396500")

    def test_other_strategy_entry_still_exits_on_own_price(self):
        """다른 전략 보유 종목이라도 scalping 자기 진입가 기준으로는 청산 판정된다.

        396500: scalping 52,900 진입 → 53,000은 +0.19%로 tp(1.8%) 미달 → 청산 안 함.
        (버그 상태에서는 평단 51,816 기준 +2.28%로 즉시 익절됐었다.)
        """
        eng = _make_engine("scalping")
        entry_time = datetime.now(KST)
        eng._tick_exit_rules.register_entry("396500", "range_bottom_entry", 52900, entry_time)
        holding = _holding("396500", 51816, "breakout")
        eng._ensure_exit_registered(holding)

        # 53,000에서 청산 신호 — 자기 진입가 52,900 기준 +0.19% < tp 1.8% → None
        signal = eng._tick_exit_rules.check_exit("396500", 53000, now=entry_time)
        assert signal is None
