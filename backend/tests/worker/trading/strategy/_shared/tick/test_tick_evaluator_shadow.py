"""tick_evaluator near-miss 피처 반환 테스트 (shadow capture 준비).

evaluate_with_reason() 이 3-tuple (event, reason, details) 를 반환하고,
near-miss 탈락 케이스에서도 details dict 가 포함되어 있음을 검증한다.
"""

from datetime import datetime

from app.common.market.timezone import KST
from app.worker.trading.strategy._shared.candle import Candle
from app.worker.trading.strategy._shared.tick.orderbook import OrderbookSnapshot
from app.worker.trading.strategy._shared.tick.tick_evaluator import (
    IMBALANCE_RATIO_THRESHOLD,
    TickEventEvaluator,
)


def _feed_tick(ev: TickEventEvaluator, stock_code: str, price: int, vol: int = 200_000) -> None:
    ev.on_tick(
        stock_code,
        {
            "type": "tick",
            "current_price": price,
            "accumulated_volume": vol,
            "accumulated_trade_value": vol * price,
            "volume": vol,
            "execution_strength": 150.0,
            "trade_sign": "1",
        },
    )


def _make_bullish_candles(n: int = 15) -> list[Candle]:
    """모두 양봉인 1분봉 n개 (최신 먼저). _check_5m_uptrend 통과용."""
    # 옵션B: 3개 5분봉 모두 음봉이 아니어야 하고, 옵션D: strictly decreasing이 아니어야 함.
    # 모두 양봉 + 종가가 순수 상승이 아니어도 옵션B/D 미발동이면 통과.
    candles = []
    for i in range(n):
        p = 100.0 + i
        candles.append(
            Candle(
                timestamp=datetime.now(KST),
                open=p,
                high=p + 1,
                low=p - 1,
                close=p + 0.5,
                volume=1000,
            )
        )
    return list(reversed(candles))  # 최신 먼저


def _setup_details_reachable(ev: TickEventEvaluator, stock_code: str) -> None:
    """details 구축 구역(VWAP gate 통과 이후)에 도달하는 최소 환경.

    전략:
    - tick을 낮은 가격(10,500) 다수 주입 후 고가(11,000) 1개로 마무리
      → window VWAP ≈ 10,500, current_price=11,000 > VWAP → VWAP gate 통과
      → position=1.0(상단) → no_range_bottom 탈락이지만 details 포함
    - 5분봉 15개 양봉 주입 → 5m gate 통과 (range_bottom 후보가 아닌 경우 필요)
    - intraday VWAP 초기화 → window VWAP(60s) 폴백 사용
    - day_avg_volume 작게 → volume gate 통과
    """
    ev.update_prev_close(stock_code, 10_000)
    ev.update_day_avg_volume(stock_code, 1_000_000)  # threshold=3,000 (vol 200,000 충분히 초과)
    ev._day_high[stock_code] = 11_000
    ev._day_open[stock_code] = 10_200.0

    # 낮은 가격 다수 → VWAP 낮춤, 마지막 고가로 current_price 올림
    for _ in range(10):
        _feed_tick(ev, stock_code, 10_500)
    _feed_tick(ev, stock_code, 11_000)  # current_price=11,000 > window VWAP≈10,500

    # intraday VWAP 초기화 (window VWAP 폴백)
    ev._intraday_cum_value.clear()
    ev._intraday_cum_volume.clear()

    # 5분봉 15개 양봉: 5m gate 통과 (current이 상단이라 _is_range_bottom_candidate=False)
    candles = _make_bullish_candles(15)
    ev.update_minute_candles(stock_code, candles)


class TestEvaluateWithReasonReturnsTuple3:
    """evaluate_with_reason 이 3-tuple 을 반환하는지 기본 확인."""

    def test_returns_three_tuple_on_early_reject(self):
        """초기 탈락(no_ticks)도 3-tuple 이어야 한다."""
        ev = TickEventEvaluator()
        result = ev.evaluate_with_reason("999999")
        assert len(result) == 3, f"3-tuple 이어야 하지만 {len(result)}-tuple: {result}"

    def test_no_ticks_details_is_none(self):
        """틱 데이터 없는 종목은 details=None."""
        ev = TickEventEvaluator()
        event, reason, details = ev.evaluate_with_reason("999999")
        assert event is None
        assert "no_ticks" in reason
        assert details is None


class TestNearMissDetailsPopulated:
    """no_range_bottom 탈락 시 details 포함 여부."""

    def test_no_range_bottom_returns_details(self):
        """range_bottom 미달(현재가가 상단) → details 포함.

        현재가가 레인지 상단(position=1.0)이면 no_range_bottom 으로 탈락한다.
        이 경우 details 는 이미 구축된 상태이므로 None 이 아니어야 한다.
        """
        ev = TickEventEvaluator()
        stock_code = "000001"
        _setup_details_reachable(ev, stock_code)

        event, reason, details = ev.evaluate_with_reason(stock_code)

        assert event is None
        assert "no_range_bottom" in reason, f"예상: no_range_bottom, 실제: {reason}"
        assert details is not None, "near-miss 탈락 시 details 가 None 이어선 안 됨"
        assert "range_position" in details
        assert "range_width_pct" in details

    def test_no_range_bottom_details_has_imbalance_when_ob_present(self):
        """호가 스냅샷이 있으면 details 에 imbalance_ratio 도 포함."""
        ev = TickEventEvaluator()
        stock_code = "000002"
        _setup_details_reachable(ev, stock_code)

        snapshot = OrderbookSnapshot(
            ts=datetime.now(KST),
            bid_prices=[11_000, 10_995],
            ask_prices=[11_005, 11_010],
            bid_qtys=[100, 100],
            ask_qtys=[100, 100],
        )
        ev._orderbooks[stock_code] = snapshot

        event, reason, details = ev.evaluate_with_reason(stock_code)

        assert event is None
        assert details is not None
        assert "imbalance_ratio" in details

    def test_details_has_core_features(self):
        """no_range_bottom 탈락에서 details 에 핵심 피처들이 있는지 확인."""
        ev = TickEventEvaluator()
        stock_code = "000003"
        _setup_details_reachable(ev, stock_code)

        event, reason, details = ev.evaluate_with_reason(stock_code)

        assert event is None
        assert details is not None
        for key in ("range_position", "range_width_pct", "change_pct", "exec_strength"):
            assert key in details, f"details 에 {key!r} 없음: {details}"

    def test_near_miss_at_range_bottom_returns_details(self):
        """레인지 바닥 진입 시나리오에서 details 포함 확인.

        현재가를 레인지 바닥(position=0)에 놓고, VWAP gate 를 통과하는
        파라미터로 설정한다. details 가 구축된 이후의 어떤 탈락(no_range_bottom,
        no_confirm_signal, approved 포함)이든 details 는 None 이 아니어야 한다.
        """
        # min_day_high_change_pct=0 으로 market leader gate 비활성화
        ev = TickEventEvaluator(min_day_high_change_pct=0.0)
        stock_code = "000004"
        ev.update_prev_close(stock_code, 9_900)
        ev.update_day_avg_volume(stock_code, 1_000_000)
        ev._day_high[stock_code] = 10_100
        ev._day_open[stock_code] = 9_950.0

        # 바닥(10,000) 다수 주입 후 고가(10,040) 1개 → VWAP ≈ 10,003, current=10,000
        # range_width=(10040-10000)/10040 ≈ 0.4% > 0.3%, position=0 (바닥)
        # VWAP gate: current=10000 vs VWAP≈10003 → 차이 0.03% < 0.8% → 통과
        for _ in range(10):
            _feed_tick(ev, stock_code, 10_000)
        _feed_tick(ev, stock_code, 10_040)
        _feed_tick(ev, stock_code, 10_000)  # current=10,000 (바닥)

        ev._intraday_cum_value.clear()
        ev._intraday_cum_volume.clear()

        ev.update_minute_candles(stock_code, _make_bullish_candles(15))

        # imbalance 미달 스냅샷 주입
        snapshot = OrderbookSnapshot(
            ts=datetime.now(KST),
            bid_prices=[10_000, 9_995],
            ask_prices=[10_005, 10_010],
            bid_qtys=[110, 110],
            ask_qtys=[100, 100],
        )
        ev._orderbooks[stock_code] = snapshot

        event, reason, details = ev.evaluate_with_reason(stock_code)

        # details 구축 이후 탈락이므로 details 는 항상 포함 (approved 포함)
        assert details is not None, f"details 구축 이후 탈락({reason}) 인데 details=None"
        assert isinstance(details, dict)
        assert "range_position" in details


class TestEarlyRejectDetails:
    """details 구축 이전 early reject 는 details=None."""

    def test_early_reject_details_is_none(self):
        """early reject (no_ticks, blacklisted 등) 은 details=None."""
        ev = TickEventEvaluator()
        event, reason, details = ev.evaluate_with_reason("absent_code")
        assert event is None
        assert details is None

    def test_details_present_at_near_miss_stage(self):
        """details 구축 구역 도달 후 탈락하면 details 가 dict 여야 함."""
        ev = TickEventEvaluator()
        stock_code = "000005"
        _setup_details_reachable(ev, stock_code)

        event, reason, details = ev.evaluate_with_reason(stock_code)

        # _setup_details_reachable 은 no_range_bottom 으로 탈락하도록 설계됨
        assert details is not None
        assert isinstance(details, dict)


class TestApprovedReturnDetails:
    """approved 신호 발생 시 event + details 가 함께 반환되어야 한다.

    Task 2 가 approved 경로의 details 를 소비하므로 실제 통과 경로를 직접 검증한다.
    """

    def test_approved_signal_returns_event_and_details(self):
        """range_bottom + 확인 신호(orderbook_imbalance) 충족 → approved.

        강한 호가 불균형(ratio=2.0 >= 1.3)을 주입해 range_bottom_entry +
        orderbook_imbalance 가 함께 매칭되도록 한다. 이때 event 는 None 이 아니고
        reason 은 "approved", details 는 피처 dict 여야 한다.
        """
        # market leader gate(min_day_high_change_pct)만 비활성화 — 나머지 게이트는 정상 통과
        ev = TickEventEvaluator(min_day_high_change_pct=0.0)
        stock_code = "000006"
        ev.update_prev_close(stock_code, 9_900)
        ev.update_day_avg_volume(stock_code, 1_000_000)
        ev._day_high[stock_code] = 10_100
        ev._day_open[stock_code] = 9_950.0

        # 바닥(10,000) 다수 + 고가(10,040) 1개 → range_bottom 후보, VWAP gate 통과
        for _ in range(10):
            _feed_tick(ev, stock_code, 10_000)
        _feed_tick(ev, stock_code, 10_040)
        _feed_tick(ev, stock_code, 10_000)  # current=10,000 (바닥)

        ev._intraday_cum_value.clear()
        ev._intraday_cum_volume.clear()

        ev.update_minute_candles(stock_code, _make_bullish_candles(15))

        # 강한 매수 우위 호가: bid 합 / ask 합 = 400/200 = 2.0 >= 1.3 → orderbook_imbalance
        snapshot = OrderbookSnapshot(
            ts=datetime.now(KST),
            bid_prices=[10_000, 9_995],
            ask_prices=[10_005, 10_010],
            bid_qtys=[200, 200],
            ask_qtys=[100, 100],
        )
        ev._orderbooks[stock_code] = snapshot

        event, reason, details = ev.evaluate_with_reason(stock_code)

        assert event is not None, f"approved 되어야 하지만 탈락: {reason}"
        assert reason == "approved"
        assert "range_bottom_entry" in event.signals
        assert details is not None
        assert isinstance(details, dict)
        # approved 경로 details 는 SignalEvent.details 와 동일 객체여야 함 (Task 2 소비 대상)
        assert event.details is details
        for key in ("imbalance_ratio", "range_position", "range_width_pct", "change_pct"):
            assert key in details, f"details 에 {key!r} 없음: {details}"
        assert details["imbalance_ratio"] >= IMBALANCE_RATIO_THRESHOLD
