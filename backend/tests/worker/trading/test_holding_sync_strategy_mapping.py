"""HoldingSync._find_recent_strategy_type 우선순위 매핑 테스트.

오늘 매수 trade가 reconciler에 의해 일시적으로 rejected 로 강등된 경우에도
정확한 strategy_type 으로 holding 을 INSERT 해야 한다. 우선순위:
  1) 오늘 disclosure 의 is_representative=True (rcept_no prefix 로 strategy 도출)
  2) 오늘 trade (status 무관, rejected 포함)
  3) 과거 filled/simulated/unconfirmed trade (기존 fallback)
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.worker.trading.executor.holding_sync import HoldingSync


class _ScalarResult:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


def _make_db(disclosure=None, today_trade=None, recent_trade=None, net_open_strategy=None):
    """SQL fragment 매칭 기반 fake DB.

    실제 SQLAlchemy 쿼리의 컴파일된 문자열에는 FROM 절이 들어 있어 distinguishable.
    """
    call_log: list[str] = []

    async def execute(stmt):
        text = str(stmt)
        call_log.append(text)
        if "FROM disclosure" in text:
            return _ScalarResult(disclosure)
        if "FROM trade" in text:
            # net-open 우선 쿼리(GROUP BY + HAVING) → 실제 잔여 포지션 보유 전략
            if "GROUP BY trade.strategy_type" in text:
                return _ScalarResult(net_open_strategy)
            # today filter 가 들어간 쿼리 → today_trade 반환
            # fallback (status filled/simulated/unconfirmed only) → recent_trade
            if "trade.status IN" in text and "trade.created_at >=" not in text:
                return _ScalarResult(recent_trade)
            return _ScalarResult(today_trade)
        return _ScalarResult(None)

    db = MagicMock()
    db.execute = AsyncMock(side_effect=execute)
    db._call_log = call_log
    return db


@pytest.mark.asyncio
async def test_uses_today_representative_disclosure_first():
    """오늘 representative disclosure 가 있으면 그 strategy 반환 — trade 보지 않는다."""
    disclosure = SimpleNamespace(
        rcept_no="pullback_417200_20260429",
        report_nm="[눌림목] LS머트리얼즈",
    )
    db = _make_db(disclosure=disclosure, today_trade=None, recent_trade=None)
    sync = HoldingSync(db, redis_client=None)

    strategy = await sync._find_recent_strategy_type("417200", "mock")

    assert strategy == "pullback"
    # disclosure 검색만으로 결정 — trade 쿼리 안 가도 됨
    assert any("FROM disclosure" in t for t in db._call_log)


@pytest.mark.asyncio
async def test_today_rejected_trade_used_when_no_disclosure():
    """disclosure 없을 때 오늘 trade(rejected 포함)로 매핑 — reconciler 강등 시나리오."""
    today_trade = SimpleNamespace(strategy_type="pullback", status="rejected")
    db = _make_db(disclosure=None, today_trade=today_trade, recent_trade=None)
    sync = HoldingSync(db, redis_client=None)

    strategy = await sync._find_recent_strategy_type("417200", "mock")

    assert strategy == "pullback"


@pytest.mark.asyncio
async def test_falls_back_to_past_filled_trade():
    """오늘 disclosure/trade 둘 다 없으면 과거 filled trade fallback."""
    recent_trade = SimpleNamespace(strategy_type="scalping", status="filled")
    db = _make_db(disclosure=None, today_trade=None, recent_trade=recent_trade)
    sync = HoldingSync(db, redis_client=None)

    strategy = await sync._find_recent_strategy_type("098460", "mock")

    assert strategy == "scalping"


@pytest.mark.asyncio
async def test_returns_none_when_nothing_found():
    db = _make_db(disclosure=None, today_trade=None, recent_trade=None)
    sync = HoldingSync(db, redis_client=None)

    strategy = await sync._find_recent_strategy_type("000000", "mock")

    assert strategy is None


@pytest.mark.asyncio
async def test_disclosure_rcept_no_prefix_resolution():
    """rcept_no prefix 별로 정확히 매핑되는지 검증."""
    cases = [
        ("closing_002780_20260429", "closing_price"),
        ("breakout_393890_20260429", "breakout"),
        ("pullback_098460_20260429", "pullback"),
        ("ma20_pullback_000590_20260429", "swing_ma20_pullback"),
    ]
    for rcept_no, expected in cases:
        disclosure = SimpleNamespace(rcept_no=rcept_no, report_nm=None)
        db = _make_db(disclosure=disclosure)
        sync = HoldingSync(db, redis_client=None)

        strategy = await sync._find_recent_strategy_type(rcept_no.split("_")[1], "mock")

        assert strategy == expected, f"{rcept_no} → expected {expected}, got {strategy}"


@pytest.mark.asyncio
async def test_disclosure_rsi_momentum_report_name():
    """report_nm 에 [RSI모멘텀] 태그가 있으면 swing_rsi_momentum."""
    disclosure = SimpleNamespace(
        rcept_no="dart_some_id_20260429",
        report_nm="[RSI모멘텀] 어떤종목",
    )
    db = _make_db(disclosure=disclosure)
    sync = HoldingSync(db, redis_client=None)

    strategy = await sync._find_recent_strategy_type("123456", "mock")

    assert strategy == "swing_rsi_momentum"


@pytest.mark.asyncio
async def test_net_open_strategy_preferred_over_round_tripped_today_trade():
    """실제 잔여 포지션(net-open>0)을 가진 전략에 귀속 — 당일 왕복 청산한 전략(net 0)이
    가장 최근 매수여도 그쪽으로 오귀속되지 않는다.

    재현(2026-06-01 353200 대덕전자): breakout 이 전일 오버나이트 8주 보유(net_open=8,
    손절이 미체결로 KIS 잔고에 그대로) + scalping_vwap 이 당일 2주 왕복 청산(net_open=0,
    가장 최근 매수). step 2(오늘 최근 매수)만 보면 scalping_vwap 으로 오귀속되지만,
    net-open 우선 단계가 실제 보유 전략 breakout 을 돌려줘야 한다.
    """
    today_trade = SimpleNamespace(strategy_type="scalping_vwap", status="filled")
    db = _make_db(net_open_strategy="breakout", today_trade=today_trade)
    sync = HoldingSync(db, redis_client=None)

    strategy = await sync._find_recent_strategy_type("353200", "real")

    assert strategy == "breakout"


@pytest.mark.asyncio
async def test_falls_through_when_no_net_open_position():
    """net-open 포지션이 없으면(0) 기존 우선순위(오늘 trade)로 폴백 — rejected 강등 보호 유지."""
    today_trade = SimpleNamespace(strategy_type="pullback", status="rejected")
    db = _make_db(net_open_strategy=None, today_trade=today_trade)
    sync = HoldingSync(db, redis_client=None)

    strategy = await sync._find_recent_strategy_type("417200", "real")

    assert strategy == "pullback"
