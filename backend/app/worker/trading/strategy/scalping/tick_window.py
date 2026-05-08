"""틱 기반 스캘핑 — 슬라이딩 윈도우 상태 저장.

체결 틱을 최근 N초 동안만 유지해 `TickEventEvaluator` 가 1초 단위로 조회한다.
목적:
    - 거래량 임펄스 계산 (직전 1~5초 체결량)
    - 체결 임펄스 계산 (1초 체결 건수 vs 직전 5초 평균)
    - 체결강도 이동 평균 (버스트 감지)

설계 메모:
    - 파이썬 리스트 append/pop(0) 은 O(n) 이지만 종목당 60개 이하라 실용적 부담 없음
    - 멀티스레드 접근 없음 — asyncio 태스크 내 단일 루프에서 직렬 처리
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from app.common.market.timezone import KST


@dataclass(slots=True)
class Tick:
    """체결 1건 — KIS H0STCNT0 파싱 결과의 압축본."""

    ts: datetime  # KST 타임존
    price: int
    volume: int  # 해당 체결 건 수량 (volume 필드)
    trade_value: int  # 누적 거래대금 (accumulated_trade_value)
    exec_strength: float  # 체결강도 (execution_strength)
    trade_sign: str  # "1" 매수 / "5" 매도 / 기타


class TickWindow:
    """종목당 최근 N초 체결 틱 슬라이딩 윈도우."""

    def __init__(self, window_sec: float = 5.0) -> None:
        self._window = timedelta(seconds=window_sec)
        self._ticks: list[Tick] = []
        self._prev_accumulated_volume: int = 0
        self._prev_accumulated_trade_value: int = 0

    # ── 입력 ──────────────────────────────────────────

    def add_tick(self, parsed: dict) -> Tick | None:
        """ws_client `_parse_tick_data` 결과를 받아 윈도우에 추가.

        Returns:
            추가된 Tick. 유효하지 않으면 None.
        """
        if parsed.get("type") != "tick":
            return None
        try:
            price = int(parsed.get("current_price") or 0)
            accumulated_volume = int(parsed.get("accumulated_volume") or 0)
            accumulated_trade_value = int(parsed.get("accumulated_trade_value") or 0)
        except (TypeError, ValueError):
            return None
        if price <= 0:
            return None

        # 구간 체결량 = 이번 누적 - 직전 누적 (첫 틱은 0)
        if self._prev_accumulated_volume and accumulated_volume >= self._prev_accumulated_volume:
            volume_delta = accumulated_volume - self._prev_accumulated_volume
        else:
            volume_delta = int(parsed.get("volume") or 0)

        if self._prev_accumulated_trade_value and accumulated_trade_value >= self._prev_accumulated_trade_value:
            trade_value_delta = accumulated_trade_value - self._prev_accumulated_trade_value
        else:
            trade_value_delta = price * volume_delta

        self._prev_accumulated_volume = accumulated_volume
        self._prev_accumulated_trade_value = accumulated_trade_value

        tick = Tick(
            ts=datetime.now(KST),
            price=price,
            volume=volume_delta,
            trade_value=trade_value_delta,
            exec_strength=float(parsed.get("execution_strength") or 0.0),
            trade_sign=str(parsed.get("trade_sign") or ""),
        )
        self._ticks.append(tick)
        self._evict_old(tick.ts)
        return tick

    def _evict_old(self, now: datetime) -> None:
        cutoff = now - self._window
        # 대부분의 경우 앞쪽 1~2개만 제거되므로 while pop(0) 이면 충분
        while self._ticks and self._ticks[0].ts < cutoff:
            self._ticks.pop(0)

    # ── 조회 ──────────────────────────────────────────

    @property
    def tick_count(self) -> int:
        return len(self._ticks)

    def volume_sum(self, last_seconds: float | None = None) -> int:
        """최근 N초 체결량 합. last_seconds=None 이면 전체 윈도우."""
        if last_seconds is None:
            return sum(t.volume for t in self._ticks)
        cutoff = datetime.now(KST) - timedelta(seconds=last_seconds)
        return sum(t.volume for t in self._ticks if t.ts >= cutoff)

    def trade_value_sum(self, last_seconds: float | None = None) -> int:
        if last_seconds is None:
            return sum(t.trade_value for t in self._ticks)
        cutoff = datetime.now(KST) - timedelta(seconds=last_seconds)
        return sum(t.trade_value for t in self._ticks if t.ts >= cutoff)

    def tick_count_last(self, last_seconds: float) -> int:
        cutoff = datetime.now(KST) - timedelta(seconds=last_seconds)
        return sum(1 for t in self._ticks if t.ts >= cutoff)

    def buy_volume(self, last_seconds: float | None = None) -> int:
        """체결 sign="1" (매수 체결) 의 volume 합. last_seconds=None 이면 전체 윈도우."""
        if last_seconds is None:
            return sum(t.volume for t in self._ticks if t.trade_sign == "1")
        cutoff = datetime.now(KST) - timedelta(seconds=last_seconds)
        return sum(t.volume for t in self._ticks if t.trade_sign == "1" and t.ts >= cutoff)

    def sell_volume(self, last_seconds: float | None = None) -> int:
        """체결 sign="5" (매도 체결) 의 volume 합. last_seconds=None 이면 전체 윈도우."""
        if last_seconds is None:
            return sum(t.volume for t in self._ticks if t.trade_sign == "5")
        cutoff = datetime.now(KST) - timedelta(seconds=last_seconds)
        return sum(t.volume for t in self._ticks if t.trade_sign == "5" and t.ts >= cutoff)

    def buy_volume_ratio(self, last_seconds: float | None = None) -> float | None:
        """매수 체결 / (매수 + 매도) 체결 비율. 데이터 없으면 None.

        1.0 = 매수만, 0.0 = 매도만, 0.5 = 균형.
        marker 체결(trade_sign 미지정) 은 분모/분자에 포함 안 됨 — 매수/매도 우세 판정에 영향 없음.
        """
        buy = self.buy_volume(last_seconds)
        sell = self.sell_volume(last_seconds)
        total = buy + sell
        if total <= 0:
            return None
        return buy / total

    def avg_exec_strength(self, last_seconds: float | None = None) -> float:
        """체결강도 평균. 데이터 없으면 0.0."""
        seq = (
            self._ticks
            if last_seconds is None
            else [t for t in self._ticks if t.ts >= datetime.now(KST) - timedelta(seconds=last_seconds)]
        )
        if not seq:
            return 0.0
        return sum(t.exec_strength for t in seq) / len(seq)

    def latest_price(self) -> int:
        return self._ticks[-1].price if self._ticks else 0

    def price_change_rate(self, last_seconds: float) -> float:
        """최근 N초 가격 변화율 (%). 최초 대비 최종."""
        cutoff = datetime.now(KST) - timedelta(seconds=last_seconds)
        window = [t for t in self._ticks if t.ts >= cutoff]
        if len(window) < 2 or window[0].price <= 0:
            return 0.0
        return (window[-1].price - window[0].price) / window[0].price * 100.0

    def range_high(self) -> int:
        """윈도우 내 최고가."""
        return max((t.price for t in self._ticks), default=0)

    def range_low(self) -> int:
        """윈도우 내 최저가."""
        return min((t.price for t in self._ticks), default=0)

    def price_position_in_range(self) -> float:
        """현재가가 윈도우 구간 내 어디에 있는지. 0.0=최저, 1.0=최고.

        변동 구간이 0이면 0.5 반환 (판정 불가).
        """
        if not self._ticks:
            return 0.5
        high = self.range_high()
        low = self.range_low()
        if high <= low:
            return 0.5
        return (self._ticks[-1].price - low) / (high - low)

    def vwap(self, last_seconds: float | None = None) -> float:
        """최근 N초 거래대금 가중 평균가 (VWAP). 데이터 없으면 0.0."""
        if last_seconds is None:
            seq = self._ticks
        else:
            cutoff = datetime.now(KST) - timedelta(seconds=last_seconds)
            seq = [t for t in self._ticks if t.ts >= cutoff]
        vol = sum(t.volume for t in seq)
        if vol <= 0:
            return 0.0
        return sum(t.trade_value for t in seq) / vol

    def range_width_pct(self) -> float:
        """변동 구간 폭 (%). low 대비 high 변화율."""
        low = self.range_low()
        high = self.range_high()
        if low <= 0:
            return 0.0
        return (high - low) / low * 100.0

    def clear(self) -> None:
        """웹소켓 재연결 등 상태 오염 시 플러시."""
        self._ticks.clear()
        self._prev_accumulated_volume = 0
        self._prev_accumulated_trade_value = 0
