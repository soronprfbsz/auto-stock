"""세션 분류기 — 시각을 받아 SessionState 로 분류한다.

KST 기준. seeds.py 에서 정의한 세션 리스트를 순회해 start <= time < end 인
첫 구간을 반환한다. 일치하는 구간이 없으면 "closed".

is_eod_exit_window 는 EOD 강제 청산 시각(기본 15:20) 이후에 True.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time

from app.common.market.timezone import KST
from app.worker.trading.strategy.scalping_momentum.config import EodExitConfig, SessionConfig


@dataclass(frozen=True)
class SessionState:
    name: str
    volume_multiplier: float | None
    entry_allowed: bool
    is_eod_exit_window: bool


_CLOSED_SESSION = SessionState(
    name="closed",
    volume_multiplier=None,
    entry_allowed=False,
    is_eod_exit_window=False,
)


def _parse_hhmm(raw: str) -> time:
    hh, mm = raw.split(":")
    return time(int(hh), int(mm))


class SessionClassifier:
    """세션 경계 테이블을 pre-compute 해 classify() 는 O(N) 순회만 수행."""

    def __init__(self, sessions: list[SessionConfig], eod_exit: EodExitConfig) -> None:
        self._ranges: list[tuple[time, time, SessionConfig]] = []
        for s in sessions:
            self._ranges.append((_parse_hhmm(s.start), _parse_hhmm(s.end), s))
        self._eod_exit_time = time(eod_exit.hour, eod_exit.minute)

    def classify(self, now: datetime) -> SessionState:
        """현재 시각을 분류.

        naive datetime 이 들어와도 KST 로 간주한다.
        """
        if now.tzinfo is None:
            now_kst = now.replace(tzinfo=KST)
        else:
            now_kst = now.astimezone(KST)

        t = now_kst.time()
        is_eod = t >= self._eod_exit_time

        for start, end, cfg in self._ranges:
            if start <= t < end:
                return SessionState(
                    name=cfg.name,
                    volume_multiplier=cfg.volume_multiplier,
                    entry_allowed=cfg.entry_allowed and not is_eod,
                    is_eod_exit_window=is_eod,
                )
        return SessionState(
            name="closed",
            volume_multiplier=None,
            entry_allowed=False,
            is_eod_exit_window=is_eod,
        )
