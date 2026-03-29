"""기술적 지표 추상 인터페이스"""

from abc import ABC, abstractmethod


class IndicatorBase(ABC):
    """기술적 지표 Base 클래스"""

    @property
    @abstractmethod
    def name(self) -> str:
        """지표 이름"""
        ...

    @abstractmethod
    def calculate(self, prices: list[float], **kwargs) -> dict:
        """지표 계산. prices: 최신→과거 순서의 종가 리스트"""
        ...

    def has_signal(self, result: dict) -> str | None:
        """매매 신호 판단. 'buy' | 'sell' | None 반환"""
        return None
