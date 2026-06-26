"""FRED 일별 지수 종가 클라이언트 + 순수 파서.

FRED observations API(인증=무료 API 키):
  https://api.stlouisfed.org/fred/series/observations
    ?series_id=SP500&api_key=<KEY>&file_type=json
    &observation_start=YYYY-MM-DD&observation_end=YYYY-MM-DD
응답 JSON: {"observations":[{"date":"2026-06-23","value":"5510.5"}, ...]}.
거래 없는 날·결측은 value="." → 건너뛴다. FRED는 종가(레벨)만 제공.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx
import structlog

logger = structlog.get_logger()

FRED_OBSERVATIONS_URL = "https://api.stlouisfed.org/fred/series/observations"


@dataclass(slots=True)
class FredBar:
    date: str  # YYYY-MM-DD (US 거래일)
    close: float


def parse_fred_observations(payload: dict[str, Any]) -> list[FredBar]:
    """FRED observations JSON을 FredBar 리스트로 파싱(순수 함수).

    value="."(결측·휴장)·빈 값·숫자 아님은 건너뛴다.
    """
    obs = payload.get("observations")
    if not isinstance(obs, list):
        return []
    bars: list[FredBar] = []
    for o in obs:
        if not isinstance(o, dict):
            continue
        date = str(o.get("date", "")).strip()
        raw = str(o.get("value", "")).strip()
        if not date or not raw or raw == ".":
            continue
        try:
            close = float(raw)
        except ValueError:
            continue
        bars.append(FredBar(date=date, close=close))
    return bars


class FredClient:
    """FRED 일별 시계열 HTTP 클라이언트."""

    def __init__(self, api_key: str, timeout: float = 20.0) -> None:
        self._api_key = api_key
        self._timeout = timeout

    async def fetch_daily(self, series_id: str, start_date: str, end_date: str) -> list[FredBar]:
        """series_id(예: 'SP500')의 [start_date, end_date] 일별 종가. 날짜는 YYYY-MM-DD."""
        if not self._api_key:
            raise ValueError("FRED_API_KEY 미설정 — FRED 시계열 조회 불가")
        params = {
            "series_id": series_id,
            "api_key": self._api_key,
            "file_type": "json",
            "observation_start": start_date,
            "observation_end": end_date,
        }
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            resp = await client.get(FRED_OBSERVATIONS_URL, params=params)
            resp.raise_for_status()
            bars = parse_fred_observations(resp.json())
        if not bars:
            logger.warning("fred: 관측치 없음", series_id=series_id)
        return bars
