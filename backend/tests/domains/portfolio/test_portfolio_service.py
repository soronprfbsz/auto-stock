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


@pytest.mark.asyncio
async def test_get_balance_uses_holding_profit_sum_over_kis_summary(monkeypatch):
    async def _fake_create_kis_stock(_redis):
        return _FakeKisStock()

    monkeypatch.setattr("app.domains.portfolio.services.create_kis_stock", _fake_create_kis_stock)

    balance = await PortfolioService.get_balance(_FakeRedis(), _FakeDB())

    assert balance.total_profit_loss == 3_000
    assert balance.total_profit_rate == 0.15
