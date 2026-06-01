from types import SimpleNamespace

import pytest

from app.domains.portfolio.services import PortfolioService
from app.external.kis.models import BalanceItem, BalanceSummary


class _FakeRedis:
    async def get(self, _key):
        return "mock"


class _FakeKisStock:
    async def get_balance(self):
        return BalanceSummary(
            total_eval_amount=10_003_000,
            stock_eval_amount=2_003_000,
            total_profit_loss=-11_442,
            deposit=8_000_000,
            purchase_amount=2_000_000,
            net_asset=10_003_000,
            items=[
                BalanceItem(
                    stock_code="005930",
                    stock_name="삼성전자",
                    quantity=10,
                    sellable_quantity=10,
                    average_price=200_000,
                    current_price=200_300,
                    eval_amount=2_003_000,
                    profit_loss=3_000,
                    profit_rate=0.15,
                ),
            ],
        )


class _FakeDB:
    async def execute(self, _stmt):
        return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []))


class _FakeDBWithHoldings:
    """select(Holding) 결과를 주입하는 페이크 DB."""

    def __init__(self, holdings):
        self._holdings = holdings

    async def execute(self, _stmt):
        return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: self._holdings))


@pytest.mark.asyncio
async def test_get_balance_uses_holding_profit_sum_over_kis_summary(monkeypatch):
    async def _fake_create_kis_stock(_redis):
        return _FakeKisStock()

    monkeypatch.setattr("app.domains.portfolio.services.create_kis_stock", _fake_create_kis_stock)

    balance = await PortfolioService.get_balance(_FakeRedis(), _FakeDB())

    assert balance.total_profit_loss == 3_000
    assert balance.total_profit_rate == 0.15


@pytest.mark.asyncio
async def test_get_balance_expands_one_item_per_strategy(monkeypatch):
    """한 종목을 2개 전략으로 보유하면 전략별 실제 매수정보로 2개 아이템이 나온다."""

    async def _fake_create_kis_stock(_redis):
        return _FakeKisStock()

    monkeypatch.setattr("app.domains.portfolio.services.create_kis_stock", _fake_create_kis_stock)

    holdings = [
        SimpleNamespace(
            stock_code="005930", stock_name="삼성전자", strategy_type="swing",
            quantity=6, average_buy_price=200_000, trading_mode="mock",
        ),
        SimpleNamespace(
            stock_code="005930", stock_name="삼성전자", strategy_type="scalping",
            quantity=4, average_buy_price=199_000, trading_mode="mock",
        ),
    ]

    balance = await PortfolioService.get_balance(_FakeRedis(), _FakeDBWithHoldings(holdings))

    samsung = [i for i in balance.items if i.stock_code == "005930"]
    assert len(samsung) == 2  # KIS는 1개 포지션이지만 전략 수만큼 전개

    by_strategy = {i.strategy_type: i for i in samsung}
    assert set(by_strategy) == {"swing", "scalping"}

    # 각 전략의 '실제 매수 정보'(수량·평단)가 그대로 노출
    assert by_strategy["swing"].quantity == 6
    assert by_strategy["swing"].average_price == 200_000
    assert by_strategy["scalping"].quantity == 4
    assert by_strategy["scalping"].average_price == 199_000

    # 현재가(200_300, KIS 공통) 기준 전략별 평가/손익 계산
    assert by_strategy["swing"].current_price == 200_300
    assert by_strategy["swing"].eval_amount == 200_300 * 6
    assert by_strategy["swing"].profit_loss == (200_300 - 200_000) * 6
    assert by_strategy["scalping"].profit_loss == (200_300 - 199_000) * 4
