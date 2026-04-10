"""등락률/가격 필터"""

from app.domains.screener.filters.base import ScreenerFilterBase
from app.external.kis.models import RankItem


class PriceMomentumFilter(ScreenerFilterBase):
    def __init__(
        self,
        min_change_rate: float = 2.0,
        max_change_rate: float = 15.0,
        max_price: int = 500000,
    ) -> None:
        self._min_rate = min_change_rate
        self._max_rate = max_change_rate
        self._max_price = max_price

    def passes(self, item: RankItem) -> bool:
        if item.current_price > self._max_price:
            return False
        if item.change_rate < self._min_rate:
            return False
        if item.change_rate > self._max_rate:
            return False
        return True
