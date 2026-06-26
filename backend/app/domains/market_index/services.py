"""시장 지수 일별 시세 적재 서비스.

US(S&P500/Nasdaq)는 FRED, KR(KOSPI/KOSDAQ)는 KIS 국내업종 일봉에서 fetch →
(index_code, trade_date) 멱등 upsert. Stooq/Yahoo는 서버 차단으로 사용 불가(2026-06-25 실측).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.market_index.repositories import MarketIndexRepository
from app.external.fred.client import FredClient
from app.external.kis.domestic_stock import KisDomesticStock

logger = structlog.get_logger()


@dataclass(frozen=True, slots=True)
class _IndexSource:
    source: str  # "fred" | "kis"
    remote_code: str  # FRED series_id 또는 KIS 업종코드


# 내부 정규 코드 → (소스, 원격 코드)
INDEX_SOURCES: dict[str, _IndexSource] = {
    "SPX": _IndexSource("fred", "SP500"),  # S&P 500
    "NDQ": _IndexSource("fred", "NASDAQCOM"),  # Nasdaq Composite
    "KOSPI": _IndexSource("kis", "0001"),
    "KOSDAQ": _IndexSource("kis", "1001"),
}
ALL_INDEX_CODES: list[str] = list(INDEX_SOURCES)


class MarketIndexService:
    def __init__(
        self,
        db: AsyncSession,
        fred_client: FredClient | None = None,
        kis_stock: KisDomesticStock | None = None,
    ) -> None:
        self.db = db
        self.repo = MarketIndexRepository(db)
        self._fred = fred_client
        self.kis = kis_stock

    def _fred_client(self) -> FredClient:
        if self._fred is None:
            from app.config import settings

            self._fred = FredClient(settings.fred_api_key)
        return self._fred

    @staticmethod
    def _row(
        index_code: str,
        trade_date: date,
        open_: float,
        high: float,
        low: float,
        close: float,
        volume: int | None,
    ) -> dict[str, Any]:
        return {
            "index_code": index_code,
            "trade_date": trade_date,
            "open_price": open_,
            "high_price": high,
            "low_price": low,
            "close_price": close,
            "volume": volume,
            "source": "fred" if index_code in ("SPX", "NDQ") else "kis",
        }

    async def _fetch_fred(
        self, index_code: str, series_id: str, start_yyyymmdd: str, end_yyyymmdd: str
    ) -> list[dict[str, Any]]:
        # FRED는 YYYY-MM-DD, 종가만 → OHLC를 close로 채움
        start = datetime.strptime(start_yyyymmdd, "%Y%m%d").strftime("%Y-%m-%d")
        end = datetime.strptime(end_yyyymmdd, "%Y%m%d").strftime("%Y-%m-%d")
        bars = await self._fred_client().fetch_daily(series_id, start, end)
        return [
            self._row(index_code, date.fromisoformat(b.date), b.close, b.close, b.close, b.close, None) for b in bars
        ]

    async def _fetch_kis(
        self, index_code: str, kis_code: str, start_yyyymmdd: str, end_yyyymmdd: str
    ) -> list[dict[str, Any]]:
        if self.kis is None:
            raise ValueError("KIS 클라이언트 미주입 — KR 지수 조회 불가")
        bars = await self.kis.get_index_daily_range(kis_code, start_yyyymmdd, end_yyyymmdd)
        return [
            self._row(
                index_code,
                datetime.strptime(b.date, "%Y%m%d").date(),
                b.open,
                b.high,
                b.low,
                b.close,
                b.volume,
            )
            for b in bars
        ]

    async def ingest(self, index_codes: list[str], start_date: str, end_date: str) -> dict[str, int]:
        """index_codes의 [start_date, end_date](YYYYMMDD) 일봉을 적재. 코드별 건수 반환.

        flush만 하고 commit은 호출자 책임. 한 코드 실패는 격리(건너뛰고 계속).
        """
        out: dict[str, int] = {}
        for code in index_codes:
            src = INDEX_SOURCES.get(code)
            if src is None:
                logger.warning("market_index: 알 수 없는 코드", code=code)
                out[code] = 0
                continue
            try:
                if src.source == "fred":
                    rows = await self._fetch_fred(code, src.remote_code, start_date, end_date)
                else:
                    rows = await self._fetch_kis(code, src.remote_code, start_date, end_date)
                out[code] = await self.repo.upsert_daily(rows)
                logger.info("market_index 적재", code=code, source=src.source, n=out[code])
            except Exception as e:
                logger.warning(
                    "market_index 적재 실패",
                    code=code,
                    error=f"{type(e).__name__}: {e}",
                )
                out[code] = 0
        return out
