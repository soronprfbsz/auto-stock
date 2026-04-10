"""스크리너 필터 추상 인터페이스"""

from abc import ABC, abstractmethod

from app.external.kis.models import RankItem


class ScreenerFilterBase(ABC):
    @abstractmethod
    def passes(self, item: RankItem) -> bool: ...
