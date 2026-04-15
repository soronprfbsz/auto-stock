"""EntryRuleEvaluator 8 AND 실패 순서 테스트."""

from datetime import datetime

from app.common.market.timezone import KST
from app.worker.trading.strategy.scalping_momentum.config import EntryConfig
from app.worker.trading.strategy.scalping_momentum.entry_rules import (
    EntryContext,
    EntryRuleEvaluator,
)
from app.worker.trading.strategy.scalping_momentum.session import SessionState


def _ok_session() -> SessionState:
    return SessionState(name="morning", volume_multiplier=3.0, entry_allowed=True, is_eod_exit_window=False)


def _blocked_session() -> SessionState:
    return SessionState(name="pre_open", volume_multiplier=None, entry_allowed=False, is_eod_exit_window=False)


def _base_ctx(**overrides) -> EntryContext:
    data = dict(
        stock_code="005930",
        now=datetime(2026, 4, 15, 9, 30, tzinfo=KST),
        current_price=10500.0,
        prev_close=10000.0,  # +5% — 경계 상한
        last_candle_open=10400.0,
        last_candle_close=10500.0,
        vwap=10200.0,
        rsi=60.0,
        ma5=10400.0,
        ma20=10200.0,
        ma60=10000.0,
        day_high_before_last_bar=10450.0,
        prior_5d_high=10450.0,
        volume_last_bar=30_000,
        volume_avg_20bar=5_000.0,  # 30000 / 5000 = 6x → morning 3.0x 통과
        sector_etf_change_pct=None,
        session=_ok_session(),
    )
    data.update(overrides)
    return EntryContext(**data)


def test_approved_on_all_conditions_met():
    ev = EntryRuleEvaluator(EntryConfig())
    ctx = _base_ctx(prev_close=10400.0)  # +0.96% — 경계 내부
    d = ev.evaluate(ctx)
    assert d.approved, d.reason
    assert d.reason == "approved"


def test_session_blocked_first():
    ev = EntryRuleEvaluator(EntryConfig())
    ctx = _base_ctx(session=_blocked_session())
    d = ev.evaluate(ctx)
    assert d.approved is False
    assert d.reason == "session_blocked"


def test_not_bullish_close_fails_before_rsi():
    ev = EntryRuleEvaluator(EntryConfig())
    # 음봉 + RSI 정상 → bullish_close 단계에서 탈락
    ctx = _base_ctx(last_candle_open=10500.0, last_candle_close=10400.0)
    d = ev.evaluate(ctx)
    assert d.reason == "not_bullish_close"


def test_rsi_out_of_band():
    ev = EntryRuleEvaluator(EntryConfig())
    ctx = _base_ctx(rsi=75.0, prev_close=10400.0)
    d = ev.evaluate(ctx)
    assert d.reason == "rsi_out_of_band"


def test_prev_close_gain_too_high():
    ev = EntryRuleEvaluator(EntryConfig())
    # +6% 등락 → 상한 초과
    ctx = _base_ctx(prev_close=9900.0)
    d = ev.evaluate(ctx)
    assert d.reason == "prev_close_gain_out_of_band"


def test_ma_not_aligned_fails_after_prev_close():
    ev = EntryRuleEvaluator(EntryConfig())
    ctx = _base_ctx(prev_close=10400.0, ma5=9000.0, ma20=10200.0, ma60=10000.0)
    d = ev.evaluate(ctx)
    assert d.reason == "ma_not_aligned"


def test_below_vwap():
    ev = EntryRuleEvaluator(EntryConfig())
    ctx = _base_ctx(prev_close=10400.0, vwap=11000.0)
    d = ev.evaluate(ctx)
    assert d.reason == "below_vwap"


def test_no_breakout():
    ev = EntryRuleEvaluator(EntryConfig())
    # 저항선을 현재가보다 높게
    ctx = _base_ctx(prev_close=10400.0, day_high_before_last_bar=11000.0, prior_5d_high=11000.0)
    d = ev.evaluate(ctx)
    assert d.reason == "no_breakout"


def test_volume_below_session_threshold():
    ev = EntryRuleEvaluator(EntryConfig())
    # avg 10000 × 3.0 = 30000. last_bar 20000 → fail
    ctx = _base_ctx(prev_close=10400.0, volume_last_bar=20_000, volume_avg_20bar=10_000.0)
    d = ev.evaluate(ctx)
    assert d.reason == "volume_below_session_threshold"


def test_sector_momentum_is_skipped_when_config_none():
    """PM G3: EntryConfig.sector_momentum_min_pct=None 이면 섹터 평가 생략."""
    cfg = EntryConfig(sector_momentum_min_pct=None)
    ev = EntryRuleEvaluator(cfg)
    ctx = _base_ctx(prev_close=10400.0, sector_etf_change_pct=None)
    d = ev.evaluate(ctx)
    assert d.approved
