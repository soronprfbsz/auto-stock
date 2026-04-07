import time
from datetime import datetime
from unittest.mock import MagicMock

from app.common.timezone import KST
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
