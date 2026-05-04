"""등락률/가격 필터"""

from app.common.market.ticksize import krx_tick_size
from app.domains.screener.filters.base import ScreenerFilterBase
from app.external.kis.models import RankItem


class PriceMomentumFilter(ScreenerFilterBase):
    def __init__(
        self,
        min_change_rate: float = 2.0,
        max_change_rate: float = 15.0,
        max_price: int = 500000,
        min_price: int = 0,
        max_tick_size_pct: float = 0.0,
    ) -> None:
        self._min_rate = min_change_rate
        self._max_rate = max_change_rate
        self._max_price = max_price
        # 저가주 절대값 차단 — 작은 가격대 종목은 절대 슬리피지 / 노이즈 충격이 큼
        # (실측: 1800원 종목 시장가 매수 슬리피지 3틱 = 0.166%, 4860원은 1틱 = 0.103%).
        # tick_size_pct 가 KRX 1원호가 룰로는 양호해 보여도 실 슬리피지로 손실 누적.
        self._min_price = min_price
        # 호가단위 비율 차단 — 호가 점프 직후 종목(예: 50000원 100원호가 0.20%) 들의
        # 왕복 비용이 TP 의 큰 부분을 차지해 BE 승률 70%+ 요구. 비현실.
        # 0 = 비활성. 권장 0.002 (0.20%) — BE 승률 73% 임계.
        self._max_tick_size_pct = max_tick_size_pct

    def passes(self, item: RankItem) -> bool:
        if self._min_price > 0 and item.current_price < self._min_price:
            return False
        if item.current_price > self._max_price:
            return False
        if self._max_tick_size_pct > 0 and item.current_price > 0:
            tick_pct = krx_tick_size(int(item.current_price)) / item.current_price
            if tick_pct >= self._max_tick_size_pct:
                return False
        if item.change_rate < self._min_rate:
            return False
        if item.change_rate > self._max_rate:
            return False
        return True
