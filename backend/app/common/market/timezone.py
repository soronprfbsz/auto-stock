"""KST 시간대 유틸리티 — 프로젝트 전역 단일 KST 정의"""

from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))


def now_kst() -> datetime:
    """현재 KST 시각 반환"""
    return datetime.now(KST)


def to_kst(dt: datetime) -> datetime:
    """UTC datetime을 KST로 변환"""
    return dt.astimezone(KST)


def kst_date_range_to_utc(from_str: str | None, to_str: str | None) -> tuple[datetime | None, datetime | None]:
    """조회용 날짜 문자열 → UTC 범위 [start, end) 로 변환.

    프론트는 `dayjs().format("YYYY-MM-DD")` 로 **KST 기준 날짜**를 보내는데 DB의
    created_at 은 UTC 라, 날짜를 그대로 UTC 자정으로 쓰면 두 가지가 어긋난다.
        ① from == to 인 하루 조회가 빈 구간이 된다(상한이 exclusive 라 0건).
        ② KST 08:30 장전 체결은 UTC 로 전날 23:30 이라 그날 조회에서 빠진다.
    그래서 `YYYY-MM-DD` 는 **KST 하루**(00:00 ~ 익일 00:00)로 해석해 UTC 로 변환하고,
    상한은 호출부의 `created_at < end` 와 맞물리도록 exclusive 로 돌려준다.

    시각까지 포함한 ISO 8601 입력(예: `2026-07-28T06:30:00Z`)은 그 시각을 그대로 쓴다.
    """

    def parse(value: str | None, *, is_end: bool) -> datetime | None:
        if not value:
            return None
        try:
            day = datetime.strptime(value, "%Y-%m-%d")
        except ValueError:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        if is_end:
            day += timedelta(days=1)  # 상한 exclusive → 그날 24:00(KST)
        return day.replace(tzinfo=KST).astimezone(timezone.utc)

    return parse(from_str, is_end=False), parse(to_str, is_end=True)
