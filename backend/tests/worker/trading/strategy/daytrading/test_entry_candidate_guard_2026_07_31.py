"""신규 진입은 본 전략 스크리닝을 통과한 당일 후보로 한정 (2026-07-31 진단).

콜렉터는 daytrading 스캔 후보 외에도 **다른 전략의 후보**와 `_restore_holding_stocks_orb`
가 요청한 **전략 무관 보유 종목**까지 함께 구독한다. 그 틱이 `_process_tick` 으로
들어오는데 진입 루프에 "본 전략 후보인가" 가드가 없어, daytrading 스크리닝
(`max_change_rate` 등)을 한 번도 거치지 않은 종목이 ORB/VWAP 신호만으로 진입했다.

실측 사례(2026-07-31 092190 서울바이오시스): 당일 스캔 후보에 단 한 번도 오르지
못한 종목인데 pullback 전략의 잔여 보유분이라 09:30 ORB 복원 대상이 됐고,
10:10 ORB 돌파로 4,630원 매수 → 10:34 손절(-2.38%). 진입가는 전일 종가 4,155원
대비 **+11.4%** 이자 **당일 최고가** 였다. 같은 시각 스캔은 `max_change_rate=0.075`
로 매 사이클 27~36건을 정상 차단하고 있었다 — 게이트가 아니라 경로가 문제였다.

`_pipeline_ids` 는 `_run_scan` 의 후보 루프에서만 채워지므로(engine.py 참조)
"당일 스크리닝 1회 이상 통과" 와 동치다. 보유 청산은 가드보다 위에서 처리되어야
한다 — 후보에서 빠졌다고 포지션이 방치되면 안 된다.
"""

from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.common.market.timezone import KST
from app.worker.trading.strategy._shared.candle import Candle, CandleAggregator
from app.worker.trading.strategy.daytrading.engine import DayTradingEngine

STOCK = "092190"

CFG = {
    "strategy_type": "daytrading",
    "orb_candle_count": 3,
    "orb_volume_ratio": 1.5,
    "max_holdings": 3,
    "trading_windows": {
        "orb_start": "09:00",
        "orb_entry_start": "09:30",
        "orb_end": "10:30",
        "pullback_start": "10:30",
        "pullback_end": "13:00",
    },
}


def _candle(minute: int, close: float) -> Candle:
    ts = datetime(2026, 7, 31, 9, 0, tzinfo=KST) + timedelta(minutes=minute)
    return Candle(timestamp=ts, open=close - 1, high=close, low=close - 2, close=close, volume=100)


def _engine() -> DayTradingEngine:
    """ORB 돌파 직전 상태의 엔진 — 후보 등록 여부만 바꿔가며 검증한다."""
    eng = DayTradingEngine(
        db=MagicMock(),
        redis_client=MagicMock(),
        strategy_config=CFG,
        order_gateway=MagicMock(),
    )
    eng._portfolio = MagicMock()
    eng._portfolio.get_holdings = AsyncMock(return_value=[])
    eng._portfolio.get_total_asset = AsyncMock(return_value=10_000_000)

    candles = [_candle(i, 4300 + i * 10) for i in range(10)]
    agg = CandleAggregator(max_candles=200)
    agg.preload(candles)
    eng._candles[STOCK] = agg
    eng._orb.try_set_range(STOCK, candles)

    # 진입 평가 도달 여부만 관측한다 — 하류(AI·주문필터·자금)는 이 테스트의 관심사가 아니다.
    eng._orb.check_breakout_with_reason = MagicMock(return_value=(None, "stub"))
    eng._vwap_pullback.check_with_reason = MagicMock(return_value=(None, "stub"))
    return eng


async def _tick(eng: DayTradingEngine, hour: int = 10, minute: int = 0) -> None:
    await eng._process_tick(
        {"stock_code": STOCK, "current_price": 4630, "accumulated_volume": 500_000},
        datetime(2026, 7, 31, hour, minute, tzinfo=KST),
    )


class TestEntryCandidateGuard:
    @pytest.mark.asyncio
    async def test_non_candidate_stock_is_not_evaluated_for_entry(self):
        """스캔을 거치지 않은 종목(092190)은 진입 평가에 도달하지 않는다."""
        eng = _engine()
        assert STOCK not in eng._pipeline_ids

        await _tick(eng)

        eng._orb.check_breakout_with_reason.assert_not_called()

    @pytest.mark.asyncio
    async def test_scanned_candidate_is_evaluated_for_entry(self):
        """스크리닝을 통과한 후보는 종전대로 진입 평가를 받는다 — 가드가 전략을 굶기면 안 된다."""
        eng = _engine()
        eng._pipeline_ids[STOCK] = "pipe-1"

        await _tick(eng)

        eng._orb.check_breakout_with_reason.assert_called_once()

    @pytest.mark.asyncio
    async def test_holding_exit_is_processed_even_for_non_candidate(self):
        """후보가 아니어도 보유 청산은 정상 동작해야 한다 — 가드로 포지션이 방치되면 안 된다."""
        eng = _engine()
        holding = MagicMock()
        holding.stock_code = STOCK
        holding.average_buy_price = 4630
        eng._portfolio.get_holdings = AsyncMock(return_value=[holding])

        exit_signal = MagicMock()
        eng._exit_mgr.check_exit = MagicMock(return_value=exit_signal)
        eng._execute_exit = AsyncMock()

        await _tick(eng)

        eng._execute_exit.assert_awaited_once()
        args = eng._execute_exit.await_args.args
        assert args[0] is holding
        assert args[2] is exit_signal
