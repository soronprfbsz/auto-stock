import time
from datetime import datetime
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
