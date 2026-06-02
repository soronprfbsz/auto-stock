import time
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from app.common.market.timezone import KST
from app.worker.trading.strategy._shared.tick.engine import TickEngine


def _build_engine() -> TickEngine:
    return TickEngine(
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


def test_reset_intraday_state_preserves_restored_counts_on_first_call():
    """기동 직후 첫 _reset_intraday_state_if_needed 호출이 복원된 당일 진입 카운트를
    '새 거래일'로 오인해 wipe하면 안 된다.

    회귀(2026-06-01): max_daily_entries_per_stock 캡이 재시작 복원
    (_restore_daily_entry_counts) 후 첫 intraday-reset 체크(_state_date="")에서
    reset_daily 로 초기화돼, 같은 종목 재진입이 1회씩 뚫렸다(034220·005930·090710).
    """
    engine = _build_engine()
    cb = engine._tick_circuit_breaker
    cb.configure(max_daily_entries_per_stock=1)
    cb.seed_daily_entries({"034220": 2})  # 재시작 복원 시뮬레이션
    assert cb.can_enter("034220") is False  # cap(1)으로 차단되어야

    engine._reset_intraday_state_if_needed()  # 기동 후 첫 호출 — 복원분 보존해야

    assert cb.can_enter("034220") is False  # 여전히 차단(복원 유지)


def test_reset_intraday_state_clears_on_genuine_new_day():
    """진짜 거래일 롤오버(전일→당일)에는 카운터를 초기화해야 한다 (fix가 정상 reset를 막지 않음)."""
    engine = _build_engine()
    cb = engine._tick_circuit_breaker
    cb.configure(max_daily_entries_per_stock=1)
    engine._reset_intraday_state_if_needed()  # 첫 호출 = 오늘 날짜 스탬프 (초기화, reset 생략)
    cb.seed_daily_entries({"034220": 2})
    assert cb.can_enter("034220") is False

    engine._state_date = "2020-01-01"  # 과거로 강제해 새 거래일 롤오버 유발
    engine._reset_intraday_state_if_needed()

    assert cb.can_enter("034220") is True  # 새 날 → 초기화됨


async def test_dump_blacklist_snapshot_resets_stale_state_on_new_day():
    """per-cycle heartbeat(블랙리스트 publish)가 거래일 롤오버를 감지해 전일 상태를 초기화한다.

    회귀(2026-06-02): 롤오버 reset이 진입평가/청산 이벤트 경로에서만 호출돼, 신규일에
    후보가 전부 사전게이트에서 차단되면(진입평가 미도달) 전일 loss-streak가 초기화되지
    않은 채 fresh timestamp로 계속 publish됐다. 60초마다 도는 유일한 주기 경로인
    _dump_blacklist_snapshot 가 롤오버를 먼저 체크해야 한다.
    """
    engine = _build_engine()
    engine._redis = AsyncMock()
    cb = engine._tick_circuit_breaker
    engine._reset_intraday_state_if_needed()  # 첫 호출 = 오늘 날짜 스탬프
    cb.record_loss("034220")  # 전일 손절 1회 (streak=1, cooldown 없음)
    assert cb.loss_streak_snapshot() == [{"stock_code": "034220", "loss_count": 1}]

    engine._state_date = "2020-01-01"  # 전일로 강제 → 새 거래일 롤오버
    await engine._dump_blacklist_snapshot()  # 주기 heartbeat가 롤오버 감지·초기화해야

    assert cb.loss_streak_snapshot() == []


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
