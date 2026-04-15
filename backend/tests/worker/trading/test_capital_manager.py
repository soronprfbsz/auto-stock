"""CapitalManager 단위 테스트"""

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.worker.trading.executor.capital_manager import CapitalManager


@pytest.fixture
def mock_kis():
    kis = AsyncMock()
    balance = MagicMock()
    balance.deposit = 10_000_000  # 예수금 1000만원
    kis.get_balance.return_value = balance
    return kis


@pytest.fixture
def allocations():
    return {
        "scalping": 0.25,
        "daytrading": 0.25,
        "swing": 0.10,
        "pullback": 0.10,
        "closing_price": 0.10,
    }


@pytest.fixture
def cm(mock_kis, allocations):
    return CapitalManager(kis_client=mock_kis, allocations=allocations)


class TestInitialize:
    @pytest.mark.asyncio
    async def test_sets_total_available_from_kis_deposit(self, cm, mock_kis):
        await cm.initialize()
        assert cm.total_available == 10_000_000
        mock_kis.get_balance.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_resets_used_to_zero(self, cm):
        cm.reserve("scalping", 500_000)
        await cm.initialize()
        assert cm.get_remaining_capital("scalping") == cm.get_allocated_capital("scalping")

    @pytest.mark.asyncio
    async def test_raises_on_kis_failure(self, cm, mock_kis):
        mock_kis.get_balance.side_effect = Exception("KIS API 오류")
        with pytest.raises(Exception, match="KIS API 오류"):
            await cm.initialize()


class TestGetAllocatedCapital:
    @pytest.mark.asyncio
    async def test_returns_correct_amount(self, cm):
        await cm.initialize()
        assert cm.get_allocated_capital("scalping") == 2_500_000
        assert cm.get_allocated_capital("swing") == 1_000_000

    @pytest.mark.asyncio
    async def test_unknown_strategy_returns_zero(self, cm):
        await cm.initialize()
        assert cm.get_allocated_capital("unknown") == 0


class TestGetRemainingCapital:
    @pytest.mark.asyncio
    async def test_full_remaining_before_any_reserve(self, cm):
        await cm.initialize()
        assert cm.get_remaining_capital("scalping") == 2_500_000

    @pytest.mark.asyncio
    async def test_decreases_after_reserve(self, cm):
        await cm.initialize()
        cm.reserve("scalping", 1_000_000)
        assert cm.get_remaining_capital("scalping") == 1_500_000

    @pytest.mark.asyncio
    async def test_increases_after_release(self, cm):
        await cm.initialize()
        cm.reserve("scalping", 1_000_000)
        cm.release("scalping", 500_000)
        assert cm.get_remaining_capital("scalping") == 2_000_000


class TestCalculateQuantity:
    @pytest.mark.asyncio
    async def test_normal_calculation(self, cm):
        await cm.initialize()
        qty = cm.calculate_quantity("scalping", current_price=50_000, position_ratio=0.2)
        assert qty == 10

    @pytest.mark.asyncio
    async def test_returns_zero_when_insufficient(self, cm):
        await cm.initialize()
        qty = cm.calculate_quantity("swing", current_price=100_000, position_ratio=0.05)
        assert qty == 0

    @pytest.mark.asyncio
    async def test_reflects_reserve(self, cm):
        await cm.initialize()
        cm.reserve("scalping", 2_500_000)
        qty = cm.calculate_quantity("scalping", current_price=50_000, position_ratio=0.2)
        assert qty == 0

    @pytest.mark.asyncio
    async def test_high_price_stock(self, cm):
        await cm.initialize()
        qty = cm.calculate_quantity("scalping", current_price=1_000_000, position_ratio=0.2)
        assert qty == 0

    @pytest.mark.asyncio
    async def test_low_price_stock(self, cm):
        await cm.initialize()
        qty = cm.calculate_quantity("scalping", current_price=500, position_ratio=0.2)
        assert qty == 1000


class TestCalculateQuantityByTier:
    """Tier 기반 수량 계산 (scalping)"""

    @pytest.mark.asyncio
    async def test_max_tier_uses_50_percent(self, cm):
        """max tier: 배분금의 50% 사용"""
        await cm.initialize()
        # scalping 배분금: 2,500,000, max = 50%
        # invest_amount = 2,500,000 * 0.50 = 1,250,000
        # 현재가 50,000: 1,250,000 / 50,000 = 25주
        qty = cm.calculate_quantity_by_tier("scalping", current_price=50_000, signal_tier="max")
        assert qty == 25

    @pytest.mark.asyncio
    async def test_base_tier_uses_35_percent(self, cm):
        """base tier: 배분금의 35% 사용"""
        await cm.initialize()
        # scalping 배분금: 2,500,000, base = 35%
        # invest_amount = 2,500,000 * 0.35 = 875,000
        # 현재가 50,000: 875,000 / 50,000 = 17주
        qty = cm.calculate_quantity_by_tier("scalping", current_price=50_000, signal_tier="base")
        assert qty == 17

    @pytest.mark.asyncio
    async def test_min_tier_uses_25_percent(self, cm):
        """min tier: 배분금의 25% 사용"""
        await cm.initialize()
        # scalping 배분금: 2,500,000, min = 25%
        # invest_amount = 2,500,000 * 0.25 = 625,000
        # 현재가 50,000: 625,000 / 50,000 = 12주 (실제 12.5)
        qty = cm.calculate_quantity_by_tier("scalping", current_price=50_000, signal_tier="min")
        assert qty == 12

    @pytest.mark.asyncio
    async def test_default_to_min_for_unknown_tier(self, cm):
        """알 수 없는 tier: min tier로 기본값"""
        await cm.initialize()
        qty_unknown = cm.calculate_quantity_by_tier("scalping", current_price=50_000, signal_tier="unknown")
        qty_min = cm.calculate_quantity_by_tier("scalping", current_price=50_000, signal_tier="min")
        assert qty_unknown == qty_min

    @pytest.mark.asyncio
    async def test_none_tier_defaults_to_min(self, cm):
        """None tier: min tier로 기본값"""
        await cm.initialize()
        qty_none = cm.calculate_quantity_by_tier("scalping", current_price=50_000, signal_tier=None)
        qty_min = cm.calculate_quantity_by_tier("scalping", current_price=50_000, signal_tier="min")
        assert qty_none == qty_min

    @pytest.mark.asyncio
    async def test_tier_respects_reserve(self, cm):
        """reserve된 금액은 tier 계산에 반영"""
        await cm.initialize()
        cm.reserve("scalping", 2_000_000)  # 2,500,000 중 2,000,000 차감
        qty = cm.calculate_quantity_by_tier("scalping", current_price=50_000, signal_tier="max")
        # 남은 금액: 500,000, max=50%=250,000, 250,000 / 50,000 = 5주
        assert qty == 5


class TestReserveRelease:
    @pytest.mark.asyncio
    async def test_reserve_accumulates(self, cm):
        await cm.initialize()
        cm.reserve("scalping", 100_000)
        cm.reserve("scalping", 200_000)
        assert cm.get_remaining_capital("scalping") == 2_200_000

    @pytest.mark.asyncio
    async def test_release_does_not_go_below_zero(self, cm):
        await cm.initialize()
        cm.release("scalping", 9_999_999)
        assert cm.get_remaining_capital("scalping") == cm.get_allocated_capital("scalping")
