"""투자 모드별 거래 가능 시간 관리

모의투자와 실전투자의 거래 시간대를 통합 관리한다.
모든 엔진에서 이 모듈의 함수만 사용하여 시간 판단한다.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from app.common.market.timezone import KST


@dataclass(frozen=True)
class TimeSlot:
    """시작~종료 시간 (KST 기준, HH:MM)"""

    start_hour: int
    start_min: int
    end_hour: int
    end_min: int

    @property
    def start_minutes(self) -> int:
        return self.start_hour * 60 + self.start_min

    @property
    def end_minutes(self) -> int:
        return self.end_hour * 60 + self.end_min

    def contains(self, hour: int, minute: int) -> bool:
        t = hour * 60 + minute
        return self.start_minutes <= t < self.end_minutes

    def __str__(self) -> str:
        return f"{self.start_hour:02d}:{self.start_min:02d}~{self.end_hour:02d}:{self.end_min:02d}"


@dataclass(frozen=True)
class MarketSchedule:
    """투자 모드별 거래 시간표"""

    # 정규장
    regular: TimeSlot
    # 정규장 내 신규 진입 가능 시간 (시초가 변동 회피)
    entry_start_buffer_min: int  # 개장 후 N분 대기
    # 강제 청산 시작 시각
    force_exit: TimeSlot
    # 시간외 거래 (실전만)
    pre_market: TimeSlot | None = None  # 장전 시간외종가
    after_hours_close: TimeSlot | None = None  # 장후 시간외종가
    after_hours_single: TimeSlot | None = None  # 시간외 단일가

    def is_regular_open(self, hour: int, minute: int) -> bool:
        """정규장 시간인가"""
        return self.regular.contains(hour, minute)

    def is_entry_allowed(self, hour: int, minute: int) -> bool:
        """신규 진입 가능 시간인가 (정규장 + 시초가 버퍼 이후)"""
        t = hour * 60 + minute
        entry_start = self.regular.start_minutes + self.entry_start_buffer_min
        exit_start = self.force_exit.start_minutes
        return entry_start <= t < exit_start

    def is_tradable(self, hour: int, minute: int) -> bool:
        """주문 가능 시간인가 (정규장 + 시간외 포함)"""
        if self.regular.contains(hour, minute):
            return True
        if self.pre_market and self.pre_market.contains(hour, minute):
            return True
        if self.after_hours_close and self.after_hours_close.contains(hour, minute):
            return True
        if self.after_hours_single and self.after_hours_single.contains(hour, minute):
            return True
        return False

    def is_force_exit_time(self, hour: int, minute: int) -> bool:
        """강제 청산 시간인가"""
        return self.force_exit.contains(hour, minute)

    def is_closing_auction(self, hour: int, minute: int) -> bool:
        """장 마감 동시호가(15:20~15:30) 구간인가.

        force_exit 윈도우와 동일한 시각이지만, 매수 측에서 "단일가 일괄 체결 대기"
        의미로 호출할 때 사용. 체결 확인 폴링/포지션 사이징 등 매수 흐름의 분기에 활용.
        """
        return self.force_exit.contains(hour, minute)

    def next_tradable_time(self, now: datetime) -> datetime:
        """다음 거래 가능 시각 (KST) 반환"""
        now_kst = now.astimezone(KST) if now.tzinfo else now
        h, m = now_kst.hour, now_kst.minute
        t = h * 60 + m

        # 오늘 정규장 시작 전이면 → 오늘 정규장 시작
        if t < self.regular.start_minutes:
            return now_kst.replace(
                hour=self.regular.start_hour,
                minute=self.regular.start_min,
                second=0,
                microsecond=0,
            )

        # 오늘 정규장 이후 + 시간외 가능하면 → 시간외 시작
        if self.after_hours_close and t < self.after_hours_close.start_minutes:
            return now_kst.replace(
                hour=self.after_hours_close.start_hour,
                minute=self.after_hours_close.start_min,
                second=0,
                microsecond=0,
            )

        # 내일 정규장 시작
        tomorrow = now_kst + timedelta(days=1)
        return tomorrow.replace(
            hour=self.regular.start_hour,
            minute=self.regular.start_min,
            second=0,
            microsecond=0,
        )


# ── 모드별 시간표 정의 ──────────────────────────────────

MOCK_SCHEDULE = MarketSchedule(
    regular=TimeSlot(9, 0, 15, 30),
    entry_start_buffer_min=30,  # 09:30부터 진입 허용
    force_exit=TimeSlot(15, 20, 15, 30),
    pre_market=None,  # 모의투자: 시간외 미지원
    after_hours_close=None,
    after_hours_single=None,
)

REAL_SCHEDULE = MarketSchedule(
    regular=TimeSlot(9, 0, 15, 30),
    entry_start_buffer_min=30,
    force_exit=TimeSlot(15, 20, 15, 30),
    pre_market=TimeSlot(8, 30, 8, 40),  # 장전 시간외종가
    after_hours_close=TimeSlot(15, 40, 16, 0),  # 장후 시간외종가
    after_hours_single=TimeSlot(16, 0, 18, 0),  # 시간외 단일가
)


def seconds_until_kst(hour: int, minute: int = 0) -> int:
    """지정 KST 시각까지 남은 초. 최소 60초.

    target이 이미 60초 넘게 지난 경우에만 다음날로 밀린다. 그보다 짧게 지난
    경우(또는 동시각)는 "방금 도달" 상태로 보고 60초만 기다려 곧바로 재평가한다.

    호출자가 target 직전(예: 08:59:59.9xx)에 "지금은 장외"라고 판단해 진입한
    직후 이 함수 내부에서 `now_kst()`를 재호출할 때 target을 미세하게 넘어
    24시간(=다음 장)까지 잠들어버리는 경계 race condition 방지용.
    """
    from app.common.market.timezone import now_kst as _now_kst

    now = _now_kst()
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if (now - target).total_seconds() > 60:
        target += timedelta(days=1)
    return max(60, int((target - now).total_seconds()))


def get_schedule(mode: str) -> MarketSchedule:
    """거래 모드에 따른 시간표 반환"""
    return REAL_SCHEDULE if mode == "real" else MOCK_SCHEDULE


def get_schedule_summary(mode: str) -> dict:
    """API/UI에 전달할 시간표 요약 딕셔너리"""
    s = get_schedule(mode)
    result = {
        "mode": mode,
        "regular": str(s.regular),
        "entryStart": f"{s.regular.start_hour:02d}:{s.regular.start_min + s.entry_start_buffer_min:02d}",
        "forceExit": str(s.force_exit),
    }
    if s.pre_market:
        result["preMarket"] = str(s.pre_market)
    if s.after_hours_close:
        result["afterHoursClose"] = str(s.after_hours_close)
    if s.after_hours_single:
        result["afterHoursSingle"] = str(s.after_hours_single)
    return result
