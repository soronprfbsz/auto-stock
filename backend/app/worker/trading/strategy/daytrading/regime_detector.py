"""레짐 감지기

KOSPI 등락률 기반으로 시장 폭락 또는 횡보 상태를 판단하고 신규 진입을 제한한다.

- 시장 폭락 (hard block): KOSPI < -1.5%
- 횡보장 (soft block): KOSPI 등락 ±0.1% 이하 + 스캔 통과 종목 부족
"""

import structlog

from app.external.kis.domestic_stock import KisDomesticStock

logger = structlog.get_logger()


class RegimeDetector:
    """장 상태 감지 — 시장 폭락 또는 횡보장이면 신규 진입을 제한한다."""

    def __init__(self, config: dict | None = None) -> None:
        cfg = config or {}
        self._index_flat_threshold: float = cfg.get("index_flat_threshold", 0.001)
        self._market_crash_threshold: float = cfg.get("market_crash_threshold", -0.015)
        self._min_active_stocks: int = cfg.get("min_active_stocks", 0)
        # VKOSPI 임계값 (향후 KIS API 연동 시 활성화)
        self._vkospi_caution: float = cfg.get("vkospi_caution_threshold", 28)
        self._vkospi_block: float = cfg.get("vkospi_block_threshold", 35)
        self._is_sideways: bool = False
        # 마지막으로 조회한 KOSPI 등락률 — 이미 매 스캔 부르고 버리던 값이라
        # Stage 0 스냅샷에 싣는 데 추가 API 비용이 0이다. None = 조회 실패/미조회.
        self._last_index_change_rate: float | None = None

    @property
    def is_sideways(self) -> bool:
        return self._is_sideways

    @property
    def last_index_change_rate(self) -> float | None:
        """마지막 `update` 시점의 KOSPI 등락률 (부호 보존, 비율)."""
        return self._last_index_change_rate

    async def update(
        self,
        kis_stock: KisDomesticStock,
        scan_passed_count: int,
    ) -> bool:
        """레짐 상태를 갱신하고 진입 차단 여부를 반환한다."""
        sideways_signals = 0

        # 1. KOSPI 등락률 체크
        try:
            kospi = await kis_stock.get_price("0001")
            change_rate = float(kospi.change_rate or 0) / 100  # 부호 보존
            self._last_index_change_rate = change_rate

            # 시장 폭락 감지 (hard block): KOSPI < -1.5%
            if change_rate < self._market_crash_threshold:
                prev = self._is_sideways
                self._is_sideways = True
                if not prev:
                    logger.info(
                        "시장 폭락 감지 — 진입 차단",
                        kospi_change=f"{change_rate:.2%}",
                        threshold=f"{self._market_crash_threshold:.2%}",
                        strategy="daytrading",
                    )
                return True

            # 횡보장 감지 (방향성 없는 flat)
            if abs(change_rate) <= self._index_flat_threshold:
                sideways_signals += 1
        except Exception:
            pass  # 지수 조회 실패 시 스킵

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
        self._last_index_change_rate = None
