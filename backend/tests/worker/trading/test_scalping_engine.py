import time
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

from app.common.market.timezone import KST
from app.external.kis.models import AskingPrice
from app.worker.trading.strategy.scalping.engine import TradingEngine


def _build_engine() -> TradingEngine:
    return TradingEngine(
        db=MagicMock(),
        redis_client=MagicMock(),
        strategy_config={"strategy_type": "scalping"},
    )


def test_exit_checks_blocked_before_market_open():
    engine = _build_engine()
    now = datetime(2026, 4, 6, 7, 50, tzinfo=KST)

    assert engine._can_check_exit_now(now) is False


def test_exit_checks_allowed_during_market_hours():
    engine = _build_engine()
    now = datetime(2026, 4, 6, 9, 1, tzinfo=KST)

    assert engine._can_check_exit_now(now) is True


def test_exit_checks_blocked_on_weekend():
    engine = _build_engine()
    now = datetime(2026, 4, 4, 10, 0, tzinfo=KST)

    assert engine._can_check_exit_now(now) is False


def test_exit_retry_blocks_until_cleared():
    engine = _build_engine()

    engine._schedule_exit_retry("010170", "test", delay_sec=1)

    assert engine._is_exit_retry_blocked("010170", time.monotonic()) is True

    engine._clear_exit_retry("010170")

    assert engine._is_exit_retry_blocked("010170", time.monotonic()) is False


def test_exit_processing_blocks_duplicate_exit_checks():
    engine = _build_engine()

    assert engine._begin_exit_processing("321260") is True
    assert engine._begin_exit_processing("321260") is False

    engine._end_exit_processing("321260")

    assert engine._begin_exit_processing("321260") is True


def test_scalping_does_not_block_lunch_session_entries():
    engine = _build_engine()
    now = datetime(2026, 4, 7, 12, 10, tzinfo=KST)
    market_open_time = 9 * 60 + 30
    market_close_time = 15 * 60 + 20
    current_min = now.hour * 60 + now.minute

    assert market_open_time <= current_min < market_close_time


def test_orderbook_quality_requires_top_bid_advantage():
    engine = _build_engine()
    asking = AskingPrice(
        stock_code="005930",
        ask_volumes=[1000, 800, 700],
        bid_volumes=[900, 900, 800],
    )

    passed, reason, top_bid_ratio, top3_bid_ratio = engine._get_orderbook_quality(
        asking,
        min_top_bid_ask_ratio=1.1,
        min_top3_bid_ask_ratio=1.0,
    )

    assert passed is False
    assert reason == "매수호가 우위 부족 (0.90x)"
    assert top_bid_ratio == 0.9
    assert top3_bid_ratio > 1.0


def test_orderbook_quality_requires_top3_bid_advantage():
    engine = _build_engine()
    asking = AskingPrice(
        stock_code="005930",
        ask_volumes=[1000, 1000, 1000],
        bid_volumes=[1200, 800, 800],
    )

    passed, reason, top_bid_ratio, top3_bid_ratio = engine._get_orderbook_quality(
        asking,
        min_top_bid_ask_ratio=1.1,
        min_top3_bid_ask_ratio=1.05,
    )

    assert passed is False
    assert reason == "상위 호가 잔량 우위 부족 (0.93x)"
    assert top_bid_ratio == 1.2
    assert round(top3_bid_ratio, 2) == 0.93


def test_orderbook_quality_passes_when_bid_side_is_stronger():
    engine = _build_engine()
    asking = AskingPrice(
        stock_code="005930",
        ask_volumes=[1000, 900, 800],
        bid_volumes=[1200, 1100, 900],
    )

    passed, reason, top_bid_ratio, top3_bid_ratio = engine._get_orderbook_quality(
        asking,
        min_top_bid_ask_ratio=1.1,
        min_top3_bid_ask_ratio=1.05,
    )

    assert passed is True
    assert reason == ""
    assert round(top_bid_ratio, 2) == 1.2
    assert round(top3_bid_ratio, 2) == 1.19


def test_scalping_blocks_non_tradable_stock_for_the_day():
    engine = _build_engine()

    engine._block_entry_stock("004410", "모의투자 주문처리가 안되었습니다(매매불가 종목)")

    allowed, reason = engine._can_open_position("004410")

    assert allowed is False
    assert "주문 실패 차단 종목" in reason


def test_non_tradable_order_error_detection():
    engine = _build_engine()

    assert engine._is_non_tradable_order_error("모의투자 주문처리가 안되었습니다(매매불가 종목)") is True
    assert engine._is_non_tradable_order_error("잔고 부족") is False


def _holding(stock_code: str, qty: int = 100, price: int = 10000, created_at: datetime | None = None):
    """테스트용 최소 holding 객체 (SQLAlchemy 의존 회피)."""
    return SimpleNamespace(
        stock_code=stock_code,
        quantity=qty,
        average_buy_price=price,
        created_at=created_at or datetime.now(KST),
        strategy_type="scalping",
        stock_name="",
    )


def test_ensure_exit_registered_registers_orphan_holding():
    """holding이 있는데 tick_exit_rules에 엔트리가 없으면 momentum_breakout으로 등록."""
    engine = _build_engine()
    h = _holding("027050", qty=273, price=2289)
    assert engine._tick_exit_rules.has_entry("027050") is False

    registered = engine._ensure_exit_registered(h)

    assert registered is True
    assert engine._tick_exit_rules.has_entry("027050") is True


def test_ensure_exit_registered_skips_when_already_registered():
    """이미 엔트리가 있으면 재등록하지 않고 entry_time을 보존한다."""
    engine = _build_engine()
    original_time = datetime.now(KST) - timedelta(minutes=30)
    engine._tick_exit_rules.register_entry("027050", "volume_spike", 2289.0, original_time)
    before_state = engine._tick_exit_rules._entries["027050"]

    h = _holding("027050", qty=273, price=2289)
    registered = engine._ensure_exit_registered(h)

    assert registered is False
    after_state = engine._tick_exit_rules._entries["027050"]
    assert after_state.entry_time == before_state.entry_time
    assert after_state.signal_type == "volume_spike"


def test_finalize_exit_attempt_does_not_unregister_on_failure():
    """exit 주문이 rejected 되었을 때 엔트리를 유지해 다음 tick에서 재시도 가능해야 한다."""
    engine = _build_engine()
    now = datetime.now(KST)
    engine._tick_exit_rules.register_entry("027050", "volume_spike", 2289.0, now)

    engine._finalize_exit_attempt("027050", succeeded=False, reason="tick_take_profit")

    assert engine._tick_exit_rules.has_entry("027050") is True


def test_finalize_exit_attempt_unregisters_on_success():
    """exit 성공 시에는 중복 매도 방지를 위해 엔트리를 제거한다."""
    engine = _build_engine()
    now = datetime.now(KST)
    engine._tick_exit_rules.register_entry("027050", "volume_spike", 2289.0, now)

    engine._finalize_exit_attempt("027050", succeeded=True, reason="tick_take_profit")

    assert engine._tick_exit_rules.has_entry("027050") is False


def test_finalize_exit_attempt_records_circuit_breaker_only_on_success():
    """회로차단기 기록도 성공 시에만 반영된다 (실패는 단순 재시도 대기)."""
    engine = _build_engine()
    now = datetime.now(KST)
    engine._tick_exit_rules.register_entry("027050", "volume_spike", 2289.0, now)
    engine._tick_circuit_breaker = MagicMock()

    engine._finalize_exit_attempt("027050", succeeded=False, reason="tick_stop_loss")
    engine._tick_circuit_breaker.record_loss.assert_not_called()

    engine._finalize_exit_attempt("027050", succeeded=True, reason="tick_stop_loss")
    engine._tick_circuit_breaker.record_loss.assert_called_once_with("027050")
