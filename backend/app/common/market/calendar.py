"""한국 증시 영업일 판별 유틸."""

from __future__ import annotations

from datetime import date, datetime

import holidays


def is_kr_holiday(value: date | datetime) -> bool:
    target = value.date() if isinstance(value, datetime) else value
    kr_holidays = holidays.country_holidays("KR", years=target.year)
    return target in kr_holidays


def is_kr_business_day(value: date | datetime) -> bool:
    target = value.date() if isinstance(value, datetime) else value
    return target.weekday() < 5 and not is_kr_holiday(target)
