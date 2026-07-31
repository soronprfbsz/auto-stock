"""진입 시점 등락률 재확인 게이트 (2026-07-31).

`screening.max_change_rate` 는 **스캔 시점 스냅샷**이라 후보 통과 뒤 급등한 종목을
걸러내지 못한다. 진입 시점에 등락률을 다시 보는 게이트가 없었고, 유일하게 존재하던
`max_change_pct`(0.24)는 과열 회피가 아니라 **상한가 근접 차단**(한국 ±30% 제한) 전용이다.

근거는 약하다 — 실측에서 +10% 초과 진입은 4건(스캔 후보였던 것 기준)뿐이고
승 2 / 패 2, 합계 -13,995원이지만 064260(-20,580) 한 건을 빼면 +6,585로 부호가 뒤집힌다.
같은 저장소에서 breakout 은 오히려 `high_change_min` 을 0.12로 **올려서** 이득을 봤다
(≥12% 승률 67% vs <12% 17%). 따라서 이 게이트는 **기본 0=비활성**으로 두고,
"스크리닝 의도가 진입에서 무력화되는 구멍"을 막을 스위치만 제공한다.
라이브 활성화는 별도 판단 사항이다.
"""

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.worker.trading.strategy.daytrading.order_filter import DayTradingOrderFilter

BLOCK_MARK = "진입 시점 과열"


def _stub_kis_stock():
    kis = MagicMock()
    asking = MagicMock()
    asking.ask_prices = [4640]
    asking.bid_prices = [4630]
    kis.get_asking_price = AsyncMock(return_value=asking)
    return kis


async def _check(f: DayTradingOrderFilter, current_price: int, prev_close: float):
    """VWAP·눌림·양봉 게이트는 통과하도록 넉넉히 주고 등락률 게이트만 관측한다."""
    return await f.check(
        _stub_kis_stock(),
        stock_code="092190",
        current_price=current_price,
        intraday_vwap=current_price * 0.97,
        intraday_high=current_price,
        recent_up_candles=3,
        prev_close=prev_close,
    )


class TestEntryOverheatGate:
    @pytest.mark.asyncio
    async def test_disabled_by_default(self):
        """기본값 0 = 비활성 — 기존 동작을 바꾸지 않는다(하위호환)."""
        f = DayTradingOrderFilter({})

        ok, reason = await _check(f, current_price=4785, prev_close=4155)  # +15.2%

        assert BLOCK_MARK not in reason
        assert ok is True, reason

    @pytest.mark.asyncio
    async def test_blocks_entry_above_threshold(self):
        """092190 실측 재현: 진입가 4,630 vs 전일 종가 4,155 = +11.4% → 차단."""
        f = DayTradingOrderFilter({"max_entry_change_pct": 0.10})

        ok, reason = await _check(f, current_price=4630, prev_close=4155)

        assert ok is False
        assert BLOCK_MARK in reason
        assert "+11.4%" in reason

    @pytest.mark.asyncio
    async def test_allows_entry_below_threshold(self):
        """+8.0% 는 통과 — ORB 는 정의상 당일 강세를 요구하므로 과하게 조이면 굶는다."""
        f = DayTradingOrderFilter({"max_entry_change_pct": 0.10})

        ok, reason = await _check(f, current_price=4487, prev_close=4155)

        assert BLOCK_MARK not in reason
        assert ok is True, reason

    @pytest.mark.asyncio
    async def test_threshold_itself_is_allowed(self):
        """경계값은 통과 — 초과분만 차단한다."""
        f = DayTradingOrderFilter({"max_entry_change_pct": 0.10})

        ok, reason = await _check(f, current_price=4400, prev_close=4000)  # 정확히 +10%

        assert BLOCK_MARK not in reason
        assert ok is True, reason

    @pytest.mark.asyncio
    async def test_skipped_when_prev_close_unknown(self):
        """prev_close 조회 실패(0)면 skip — KIS 응답 결손으로 전량 차단되면 안 된다."""
        f = DayTradingOrderFilter({"max_entry_change_pct": 0.10})

        ok, reason = await _check(f, current_price=4630, prev_close=0)

        assert BLOCK_MARK not in reason
        assert ok is True, reason

    @pytest.mark.asyncio
    async def test_falling_stock_is_not_blocked_by_this_gate(self):
        """상한 게이트다 — 하락 종목은 이 사유로 막지 않는다(하락 차단은 pre5m 게이트 몫)."""
        f = DayTradingOrderFilter({"max_entry_change_pct": 0.10})

        ok, reason = await _check(f, current_price=4475, prev_close=5090)  # -12.1%

        assert BLOCK_MARK not in reason
        assert ok is True, reason
