from datetime import date, datetime

from app.common.market.calendar import is_kr_business_day, is_kr_holiday
from app.common.market.timezone import KST


def test_weekend_is_not_business_day():
    assert is_kr_business_day(date(2026, 4, 4)) is False


def test_kr_public_holiday_is_not_business_day():
    assert is_kr_holiday(date(2026, 1, 1)) is True
    assert is_kr_business_day(date(2026, 1, 1)) is False


def test_regular_weekday_is_business_day():
    monday = datetime(2026, 4, 6, 9, 0, tzinfo=KST)
    assert is_kr_business_day(monday) is True
