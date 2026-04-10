"""거래량 급증 필터"""

from app.domains.screener.filters.base import ScreenerFilterBase
from app.external.kis.models import RankItem


class VolumeSpikeFilter(ScreenerFilterBase):
    def __init__(self, min_volume_change_rate: float = 100.0) -> None:
        self._min_rate = min_volume_change_rate

    def passes(self, item: RankItem) -> bool:
        return item.volume_change_rate >= self._min_rate
