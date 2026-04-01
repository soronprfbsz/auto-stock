"""KST 시간대 유틸리티 — 프로젝트 전역 단일 KST 정의"""

from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))


def now_kst() -> datetime:
    """현재 KST 시각 반환"""
    return datetime.now(KST)


def to_kst(dt: datetime) -> datetime:
    """UTC datetime을 KST로 변환"""
    return dt.astimezone(KST)
