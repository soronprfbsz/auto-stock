import redis.asyncio as aioredis
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.external.kis.auth import KisAuth, get_trading_mode
from app.external.kis.domestic_stock import KisDomesticStock
from app.external.kis.rest_client import KisRestClient
from app.api.portfolio.model import Holding
from app.api.portfolio.repository import PortfolioRepository
from app.api.portfolio.schema import BalanceItemResponse, BalanceResponse


class PortfolioService:
    def __init__(self, db: AsyncSession) -> None:
        self._repo = PortfolioRepository(db)

    async def get_all(self) -> list[Holding]:
        return await self._repo.find_all()

    @staticmethod
    async def get_balance(redis_client: aioredis.Redis) -> BalanceResponse:
        """KIS API를 통해 계좌 잔고 조회 (현재 거래 모드 기반)"""
        mode = await get_trading_mode(redis_client)
        auth = KisAuth(redis_client=redis_client, mode=mode)
        rest_client = KisRestClient(auth)
        kis_stock = KisDomesticStock(rest_client)

        balance = await kis_stock.get_balance()
        initial_capital = (
            settings.real_initial_capital if mode == "real"
            else settings.mock_initial_capital
        )
        return BalanceResponse(
            initial_capital=initial_capital,
            deposit=balance.deposit,
            purchase_amount=balance.purchase_amount,
            total_eval_amount=balance.total_eval_amount,
            total_profit_loss=balance.total_profit_loss,
            net_asset=balance.net_asset,
            items=[
                BalanceItemResponse(
                    stock_code=item.stock_code,
                    stock_name=item.stock_name,
                    quantity=item.quantity,
                    average_price=item.average_price,
                    current_price=item.current_price,
                    eval_amount=item.eval_amount,
                    profit_loss=item.profit_loss,
                    profit_rate=item.profit_rate,
                )
                for item in balance.items
            ],
        )
