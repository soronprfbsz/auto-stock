"""횡보장 감지기

지수 등락률, ATR 수준, 스크리닝 통과 종목수를 종합하여
장중 횡보 상태를 판단하고 신규 진입을 제한한다.
"""

import structlog

from app.external.kis.domestic_stock import KisDomesticStock

logger = structlog.get_logger()


class RegimeDetector:
    """장 상태 감지 — 횡보장이면 신규 진입을 제한한다."""

    def __init__(self, config: dict | None = None) -> None:
        cfg = config or {}
        self._index_flat_threshold: float = cfg.get("index_flat_threshold", 0.003)
        self._atr_low_ratio: float = cfg.get("atr_low_ratio", 0.7)
        self._min_active_stocks: int = cfg.get("min_active_stocks", 3)
        self._is_sideways: bool = False

    @property
    def is_sideways(self) -> bool:
        return self._is_sideways

    async def update(
        self,
        kis_stock: KisDomesticStock,
        scan_passed_count: int,
    ) -> bool:
        """횡보장 여부를 갱신하고 반환한다."""
        sideways_signals = 0

        # 1. 지수 등락률 체크 (KOSPI: 0001, KOSDAQ: 1001)
        try:
            kospi = await kis_stock.get_price("0001")
            change_rate = abs(float(kospi.change_rate or 0)) / 100
            if change_rate <= self._index_flat_threshold:
                sideways_signals += 1
        except Exception:
            pass  # 지수 조회 실패 시 이 조건 스킵

        # 2. 스크리닝 통과 종목수 부족
        if scan_passed_count < self._min_active_stocks:
            sideways_signals += 1

        # 횡보장 판정: 2개 이상 조건 충족
        prev = self._is_sideways
        self._is_sideways = sideways_signals >= 2
        if self._is_sideways and not prev:
            logger.info("횡보장 감지 — 신규 진입 제한", strategy="daytrading", signals=sideways_signals)
        elif not self._is_sideways and prev:
            logger.info("횡보장 해제 — 신규 진입 허용", strategy="daytrading")

        return self._is_sideways

    def reset_daily(self) -> None:
        self._is_sideways = False
