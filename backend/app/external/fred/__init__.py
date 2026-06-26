"""FRED(미국 St. Louis Fed) 일별 지수 시세 클라이언트.

US 지수(S&P500=SP500, Nasdaq Composite=NASDAQCOM)의 일별 종가를 공식 FRED API로 수집.
Stooq/Yahoo는 서버에서 anti-bot/rate-limit으로 차단돼 FRED(무료 API 키)를 사용한다.
FRED는 종가(지수 레벨)만 제공 — 레짐 수익률 계산엔 충분(OHLC는 close로 채움).
"""

from app.external.fred.client import FredBar, FredClient, parse_fred_observations

__all__ = ["FredBar", "FredClient", "parse_fred_observations"]
