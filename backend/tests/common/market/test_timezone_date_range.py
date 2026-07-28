"""KST 날짜 문자열 → UTC 조회 범위 변환 테스트.

배경: 프론트는 `dayjs().format("YYYY-MM-DD")` 로 **KST 기준 날짜**를 보내는데
서버는 그 값을 UTC 자정으로 해석해 `created_at < to_dt` (exclusive) 로 걸었다.
결과로 ①from==to 이면 항상 0건 ②KST 장전(08:30) 거래는 UTC 로 전날이라 누락.
"""

from datetime import datetime, timezone

from app.common.market.timezone import kst_date_range_to_utc


def _utc(y, m, d, hh=0, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=timezone.utc)


def test_same_day_range_covers_whole_kst_day():
    """from == to 인 하루 조회가 KST 하루 전체(00:00~24:00)를 포함해야 한다."""
    start, end = kst_date_range_to_utc("2026-07-28", "2026-07-28")

    # KST 2026-07-28 00:00 == UTC 2026-07-27 15:00
    assert start == _utc(2026, 7, 27, 15, 0)
    # KST 2026-07-29 00:00 == UTC 2026-07-28 15:00 (exclusive upper bound)
    assert end == _utc(2026, 7, 28, 15, 0)


def test_covers_kst_premarket_trade():
    """KST 08:30 장전 체결(UTC 로는 전날 23:30)이 그날 조회에 포함돼야 한다.

    실제 사례: free_issue 전략의 티앤엘 매수 2026-07-24 08:30 KST.
    """
    start, end = kst_date_range_to_utc("2026-07-24", "2026-07-24")
    premarket_utc = _utc(2026, 7, 23, 23, 30)  # KST 07-24 08:30

    assert start <= premarket_utc < end


def test_covers_kst_market_close_trade():
    """KST 15:20 장마감 동시호가 체결도 같은 날 조회에 포함돼야 한다."""
    start, end = kst_date_range_to_utc("2026-07-28", "2026-07-28")
    close_utc = _utc(2026, 7, 28, 6, 20)  # KST 07-28 15:20

    assert start <= close_utc < end


def test_multi_day_range_includes_last_day():
    """여러 날 범위에서 마지막 날이 통째로 빠지지 않아야 한다."""
    start, end = kst_date_range_to_utc("2026-07-20", "2026-07-24")
    last_day_trade = _utc(2026, 7, 24, 6, 0)  # KST 07-24 15:00

    assert start == _utc(2026, 7, 19, 15, 0)
    assert last_day_trade < end


def test_none_passthrough():
    """미지정(None)은 그대로 None — 필터를 걸지 않는다."""
    assert kst_date_range_to_utc(None, None) == (None, None)

    start, end = kst_date_range_to_utc("2026-07-28", None)
    assert start == _utc(2026, 7, 27, 15, 0)
    assert end is None


def test_accepts_iso_datetime_as_utc():
    """시각까지 지정한 ISO 8601 입력은 그 시각을 그대로 쓴다(하위 호환)."""
    start, end = kst_date_range_to_utc("2026-07-28T00:00:00Z", "2026-07-28T06:30:00Z")

    assert start == _utc(2026, 7, 28, 0, 0)
    assert end == _utc(2026, 7, 28, 6, 30)
