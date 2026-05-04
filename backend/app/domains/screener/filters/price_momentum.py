"""등락률/가격 필터"""

from app.domains.screener.filters.base import ScreenerFilterBase
from app.external.kis.models import RankItem


class PriceMomentumFilter(ScreenerFilterBase):
    def __init__(
        self,
        min_change_rate: float = 2.0,
        max_change_rate: float = 15.0,
        max_price: int = 500000,
        min_price: int = 0,
    ) -> None:
        self._min_rate = min_change_rate
        self._max_rate = max_change_rate
        self._max_price = max_price
        # 저가주 차단 — 호가단위 비율(tick/price) 이 큰 종목은 시장가 매수 슬리피지
        # 누적이 TP threshold 의 상당 부분을 까먹어 net 기댓값 음수.
        # 예: 1800원 + 5원 호가 = 1tick/price = 0.28% (TP 1.2% 의 1/4 가 슬리피지)
        self._min_price = min_price

    def passes(self, item: RankItem) -> bool:
        if self._min_price > 0 and item.current_price < self._min_price:
            return False
        if item.current_price > self._max_price:
            return False
        if item.change_rate < self._min_rate:
            return False
        if item.change_rate > self._max_rate:
            return False
        return True
