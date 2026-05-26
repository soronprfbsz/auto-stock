"""틱 기반 스캘핑 — 진입 제어 + 실현 PnL 계측.

- 일일 전체 halt는 제거(설정 UI 미노출 + 테스트 목적과 충돌).
- 종목별 재진입 cooldown: 동일 종목 짧은 간격 난사 방지.
- 종목별 연속 손절 tiered cooldown: 같은 종목에서 연속 손절 누적 시
  단계별로 대기 시간이 길어진다. 수익 발생 시 카운터+cooldown 즉시 리셋.
  기본 스케줄: 1회=0분, 2회=15분, 3회=30분, 4회 이상=당일 종료.
  cooldown 해제 후 VWAP/5MA 등 기존 게이트가 다시 판정 → 추세 반전 시 재진입 허용.
- 일일 PnL/손실 카운터 유지 (메트릭/UI용).
"""

from __future__ import annotations

from datetime import datetime, timedelta

from app.common.market.timezone import KST

# 장 마감까지 사실상 무제한 대기로 취급할 기준 (hard limit 도달 시)
_HARD_LIMIT_END_OF_DAY_HOUR = 15
_HARD_LIMIT_END_OF_DAY_MIN = 30

# 청산사유 분류 — record_loss/record_profit 호출 매칭용. 부분 문자열 매치.
# tick_time_exit·tick_no_momentum이 빠지면 연속손절 streak 카운터가 갱신 안 돼
# loss_streak cooldown이 무력화된다(2026-05-26 아주IB투자 027360 사례로 발견).
LOSS_EXIT_REASONS = ("stop_loss", "time_exit", "no_momentum")
PROFIT_EXIT_REASONS = ("take_profit", "be_plus", "trailing")


def classify_exit_reason(reason: str) -> str:
    """청산사유 문자열을 'loss' / 'profit' / 'unknown' 으로 분류.

    tick_time_exit·tick_no_momentum은 통계상 다수가 손실이지만 일부 +로 끝나는 경우도 있어
    이 분류는 근사(반면 PnL 부호 기반은 정확하나 시그니처 확장 필요). 운영상 streak 카운터가
    "전혀 안 갱신"되던 버그를 즉시 해소하는 우선 처방.
    """
    if not reason:
        return "unknown"
    if any(k in reason for k in LOSS_EXIT_REASONS):
        return "loss"
    if any(k in reason for k in PROFIT_EXIT_REASONS):
        return "profit"
    return "unknown"


class TickCircuitBreaker:
    """종목별 재진입 cooldown + 단계별 연속 손절 cooldown + 일일 PnL 메트릭."""

    def __init__(
        self,
        reentry_cooldown_sec: float = 30,
        loss_streak_cooldown_min: int = 15,
        loss_streak_hard_limit: int = 4,
        max_daily_entries_per_stock: int = 0,
        max_daily_losses_per_stock: int = 0,
        post_sell_cooldown_sec: float = 0,
    ) -> None:
        self._cooldown = timedelta(seconds=reentry_cooldown_sec)
        # 2회째부터 cooldown_min × (count-1) 분 대기. 예: 2회=15분, 3회=30분
        self._loss_streak_cooldown_min = loss_streak_cooldown_min
        # 이 횟수 이상 도달 시 당일 종료까지 차단 (hard limit)
        self._loss_streak_hard_limit = loss_streak_hard_limit
        # 종목별 1일 진입 횟수 cap (0 = 무제한). 동일 종목 더미노 재진입 방지.
        self._max_daily_entries_per_stock = max(0, int(max_daily_entries_per_stock))
        # 종목별 1일 손실 횟수 cap (0 = 무제한, 권장 2). profit이 와도 리셋 안 됨 (streak와 별개).
        # 익절→손실→재진입→손실 같은 누적 손실 패턴 차단(027360 027040 사례).
        self._max_daily_losses_per_stock = max(0, int(max_daily_losses_per_stock))
        # 매도 후 같은 종목 진입 금지 cooldown (초). 0=비활성, 권장 300(5분).
        # `_last_entry_ts` 기반 reentry_cooldown(buy 기준)과 직교적 — sell 직후 충동 재진입 방지.
        self._post_sell_cooldown = timedelta(seconds=max(0.0, float(post_sell_cooldown_sec)))
        self._daily_losses: int = 0
        self._daily_entries: int = 0
        self._daily_pnl: float = 0.0
        self._daily_capital_base: float = 0.0
        self._last_entry_ts: dict[str, datetime] = {}
        # 종목별 마지막 매도 시각 (post_sell_cooldown 용)
        self._last_sell_ts: dict[str, datetime] = {}
        # 종목별 연속 손절 카운터 (수익 발생 시 리셋)
        self._stock_loss_streak: dict[str, int] = {}
        # 종목별 cooldown 해제 시각 (만료 시점 지나면 자동 해제)
        self._stock_blocked_until: dict[str, datetime] = {}
        # 종목별 일일 진입 횟수 (reset_daily 시 초기화)
        self._stock_daily_entries: dict[str, int] = {}
        # 종목별 일일 손실 횟수 (profit으로 리셋 안 됨, reset_daily 시만 초기화)
        self._stock_daily_losses: dict[str, int] = {}
        self.block_reason: str = ""

    def set_capital_base(self, capital: float) -> None:
        """당일 시작 자본 설정 (PnL% 계산/로그용)."""
        if capital > 0:
            self._daily_capital_base = capital

    def configure(
        self,
        *,
        reentry_cooldown_sec: float | None = None,
        loss_streak_cooldown_min: int | None = None,
        loss_streak_hard_limit: int | None = None,
        max_daily_entries_per_stock: int | None = None,
        max_daily_losses_per_stock: int | None = None,
        post_sell_cooldown_sec: float | None = None,
    ) -> None:
        """런타임 파라미터 갱신 (DB 설정 주입)."""
        if reentry_cooldown_sec is not None:
            self._cooldown = timedelta(seconds=float(reentry_cooldown_sec))
        if loss_streak_cooldown_min is not None:
            self._loss_streak_cooldown_min = int(loss_streak_cooldown_min)
        if loss_streak_hard_limit is not None:
            self._loss_streak_hard_limit = int(loss_streak_hard_limit)
        if max_daily_entries_per_stock is not None:
            self._max_daily_entries_per_stock = max(0, int(max_daily_entries_per_stock))
        if max_daily_losses_per_stock is not None:
            self._max_daily_losses_per_stock = max(0, int(max_daily_losses_per_stock))
        if post_sell_cooldown_sec is not None:
            self._post_sell_cooldown = timedelta(seconds=max(0.0, float(post_sell_cooldown_sec)))

    def seed_daily_entries(self, counts: dict[str, int]) -> None:
        """엔진 재시작 시 당일 종목별 진입 횟수를 DB 집계로 복원한다.

        `_stock_daily_entries`는 인메모리라 트레이딩 엔진이 장중 재시작하면 0으로 리셋돼
        max_daily_entries_per_stock 캡이 무력화된다(같은 종목 재진입 난타). 시작 시 오늘 체결된
        매수 건수로 시드해 재시작과 무관하게 일일 캡이 유지되도록 한다. 누적이 아니라 대체.
        """
        self._stock_daily_entries = {code: int(n) for code, n in counts.items() if n > 0}
        self._daily_entries = sum(self._stock_daily_entries.values())

    def seed_loss_streaks(
        self,
        streak_by_stock: dict[str, tuple[int, datetime | None]],
        now: datetime | None = None,
    ) -> None:
        """엔진 재시작 시 종목별 연속 손절 streak + cooldown 복원.

        `_stock_loss_streak`/`_stock_blocked_until`도 인메모리라 재시작 시 0으로 리셋돼
        cooldown이 무력화된다(같은 종목 연속 손절 후 대기 시간 손실). 시작 시 오늘 sell trade를
        시간 역순으로 훑어 첫 profit 만나기 전까지의 연속 손실 수 = 현재 streak로 시드.

        streak_by_stock: {stock_code: (streak_count, last_loss_ts)}. streak<=0이면 무시.
        last_loss_ts 기준으로 cooldown 만료 시각을 재계산해 현재 살아있는 cooldown만 등록.
        """
        ref_now = now or datetime.now(KST)
        for code, (streak, last_ts) in streak_by_stock.items():
            if streak <= 0:
                continue
            self._stock_loss_streak[code] = int(streak)
            if last_ts is None:
                continue
            expiry = self._compute_loss_streak_cooldown(int(streak), last_ts)
            if expiry is not None and expiry > ref_now:
                self._stock_blocked_until[code] = expiry

    def seed_last_entry_ts(self, ts_by_stock: dict[str, datetime]) -> None:
        """엔진 재시작 시 종목별 마지막 진입 시각 복원 (재진입 쿨다운 영속화)."""
        self._last_entry_ts.update(ts_by_stock)

    def seed_daily_losses(self, counts: dict[str, int]) -> None:
        """엔진 재시작 시 종목별 일일 손실 횟수 복원 (max_daily_losses_per_stock cap 영속화)."""
        self._stock_daily_losses = {code: int(n) for code, n in counts.items() if n > 0}

    def seed_last_sell_ts(self, ts_by_stock: dict[str, datetime]) -> None:
        """엔진 재시작 시 종목별 마지막 매도 시각 복원 (post_sell_cooldown 영속화)."""
        self._last_sell_ts.update(ts_by_stock)

    def _end_of_day(self, now: datetime) -> datetime:
        """당일 15:30 (KST). 이미 지났으면 다음날 09:00."""
        eod = now.replace(
            hour=_HARD_LIMIT_END_OF_DAY_HOUR,
            minute=_HARD_LIMIT_END_OF_DAY_MIN,
            second=0,
            microsecond=0,
        )
        if eod <= now:
            eod = eod + timedelta(hours=17, minutes=30)  # 다음날 09:00
        return eod

    def _compute_loss_streak_cooldown(self, count: int, now: datetime) -> datetime | None:
        """연속 손절 횟수에 따른 해제 시각.
        1회: None (cooldown 없음), 2회: +15분, 3회: +30분, N회: +15×(N-1)분.
        hard_limit 이상: 당일 종료 (15:30)까지.
        """
        if count < 2:
            return None
        if count >= self._loss_streak_hard_limit:
            return self._end_of_day(now)
        minutes = self._loss_streak_cooldown_min * (count - 1)
        return now + timedelta(minutes=minutes)

    def can_enter(self, stock_code: str, now: datetime | None = None) -> bool:
        self.block_reason = ""
        if now is None:
            now = datetime.now(KST)
        if self._max_daily_entries_per_stock > 0:
            count = self._stock_daily_entries.get(stock_code, 0)
            if count >= self._max_daily_entries_per_stock:
                self.block_reason = f"max_daily_entries_per_stock({count}>={self._max_daily_entries_per_stock})"
                return False
        # 일일 손실 cap — profit으로 리셋 안 되고 누적 손실로 차단.
        if self._max_daily_losses_per_stock > 0:
            losses = self._stock_daily_losses.get(stock_code, 0)
            if losses >= self._max_daily_losses_per_stock:
                self.block_reason = f"max_daily_losses_per_stock({losses}>={self._max_daily_losses_per_stock})"
                return False
        blocked_until = self._stock_blocked_until.get(stock_code)
        if blocked_until:
            if blocked_until > now:
                streak = self._stock_loss_streak.get(stock_code, 0)
                remaining = int((blocked_until - now).total_seconds() / 60)
                self.block_reason = f"stock_loss_streak({streak}회, {remaining}분 남음)"
                return False
            # 시간 지났으면 자동 해제
            self._stock_blocked_until.pop(stock_code, None)
        # 매도 후 같은 종목 진입 cooldown (sell 시각 기준, reentry_cooldown(buy 기준)과 직교).
        if self._post_sell_cooldown.total_seconds() > 0:
            last_sell = self._last_sell_ts.get(stock_code)
            if last_sell and (now - last_sell) < self._post_sell_cooldown:
                remaining = int((self._post_sell_cooldown - (now - last_sell)).total_seconds())
                self.block_reason = f"post_sell_cooldown({remaining}s 남음)"
                return False
        last = self._last_entry_ts.get(stock_code)
        if last and (now - last) < self._cooldown:
            elapsed = (now - last).total_seconds()
            cd_sec = self._cooldown.total_seconds()
            self.block_reason = f"reentry_cooldown(elapsed={elapsed:.0f}s<min={cd_sec:.0f}s)"
            return False
        return True

    def record_entry(self, stock_code: str, now: datetime | None = None) -> None:
        self._daily_entries += 1
        self._stock_daily_entries[stock_code] = self._stock_daily_entries.get(stock_code, 0) + 1
        self._last_entry_ts[stock_code] = now or datetime.now(KST)

    def record_loss(self, stock_code: str | None = None) -> None:
        """손절 기록. stock_code 제공 시 종목별 연속 카운터 증가하고
        횟수에 따른 tiered cooldown 설정. 일일 손실 cap 용 누적 카운터도 함께 증가."""
        self._daily_losses += 1
        if stock_code:
            count = self._stock_loss_streak.get(stock_code, 0) + 1
            self._stock_loss_streak[stock_code] = count
            self._stock_daily_losses[stock_code] = self._stock_daily_losses.get(stock_code, 0) + 1
            now = datetime.now(KST)
            expiry = self._compute_loss_streak_cooldown(count, now)
            if expiry is not None:
                self._stock_blocked_until[stock_code] = expiry

    def record_profit(self, stock_code: str) -> None:
        """수익 시 해당 종목 연속 손실 카운터 + cooldown 리셋.
        단 `_stock_daily_losses`(일일 손실 cap 용)는 누적 — profit으로 리셋 안 됨."""
        self._stock_loss_streak.pop(stock_code, None)
        self._stock_blocked_until.pop(stock_code, None)

    def record_sell(self, stock_code: str, now: datetime | None = None) -> None:
        """매도 시각 기록 — post_sell_cooldown 용. profit/loss 무관 모든 sell에서 호출."""
        self._last_sell_ts[stock_code] = now or datetime.now(KST)

    def is_stock_blocked(self, stock_code: str, now: datetime | None = None) -> bool:
        """현재 시점 기준 차단 여부 (만료된 cooldown은 false)."""
        now = now or datetime.now(KST)
        until = self._stock_blocked_until.get(stock_code)
        return until is not None and until > now

    def blacklist_snapshot(self) -> list[dict]:
        """현재 cooldown 활성인 종목 목록 (UI/모니터링용)."""
        now = datetime.now(KST)
        result: list[dict] = []
        for code, until in sorted(self._stock_blocked_until.items()):
            if until > now:
                remaining = int((until - now).total_seconds())
                count = self._stock_loss_streak.get(code, 0)
                eod = self._end_of_day(now)
                is_hard = until >= eod - timedelta(minutes=1)  # 당일 종료 수준
                result.append(
                    {
                        "stock_code": code,
                        "loss_count": count,
                        "remaining_sec": remaining,
                        "expires_at": until.isoformat(),
                        "kind": "hard_limit" if is_hard else "cooldown",
                    }
                )
        return result

    def loss_streak_snapshot(self) -> list[dict]:
        """손절 누적 중이나 아직 cooldown 해제된 종목 (count ≥ 1)."""
        now = datetime.now(KST)
        result: list[dict] = []
        for code, count in sorted(self._stock_loss_streak.items()):
            if count <= 0:
                continue
            until = self._stock_blocked_until.get(code)
            if until and until > now:
                continue  # 활성 cooldown은 blacklist_snapshot에서 노출
            result.append({"stock_code": code, "loss_count": count})
        return result

    def record_pnl(self, amount: float) -> None:
        """실현 손익 금액 누적 (메트릭용)."""
        self._daily_pnl += amount

    def reset_daily(self) -> None:
        self._daily_losses = 0
        self._daily_entries = 0
        self._daily_pnl = 0.0
        self._last_entry_ts.clear()
        self._last_sell_ts.clear()
        self._stock_loss_streak.clear()
        self._stock_blocked_until.clear()
        self._stock_daily_entries.clear()
        self._stock_daily_losses.clear()
        self.block_reason = ""

    @property
    def daily_losses(self) -> int:
        return self._daily_losses

    @property
    def daily_entries(self) -> int:
        return self._daily_entries

    @property
    def daily_pnl(self) -> float:
        return self._daily_pnl

    @property
    def daily_pnl_pct(self) -> float:
        if self._daily_capital_base <= 0:
            return 0.0
        return self._daily_pnl / self._daily_capital_base
