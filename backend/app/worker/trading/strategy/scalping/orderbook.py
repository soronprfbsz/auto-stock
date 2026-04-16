"""틱 기반 스캘핑 — 호가 스냅샷.

KIS H0STASP0 (호가) 를 받아 종목당 최신 10단 호가와 잔량을 유지한다.
호가 불균형 지표 계산용.

설계 메모:
    - 10단 전부 저장하되 실제 신호 계산에는 1~2단만 쓰는 것이 정통 스캘핑
    - 타임스탬프 포함 — 오래된 스냅샷은 신호 평가 시 무시 (네트워크 지연 검출용)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from app.common.market.timezone import KST


@dataclass(slots=True)
class OrderbookSnapshot:
    """10단 호가 스냅샷."""

    ts: datetime
    ask_prices: list[int] = field(default_factory=lambda: [0] * 10)
    bid_prices: list[int] = field(default_factory=lambda: [0] * 10)
    ask_qtys: list[int] = field(default_factory=lambda: [0] * 10)
    bid_qtys: list[int] = field(default_factory=lambda: [0] * 10)
    total_ask_qty: int = 0
    total_bid_qty: int = 0

    # ── 지표 ──────────────────────────────────────────

    def imbalance_ratio(self, depth: int = 2) -> float:
        """상위 N단 호가잔량 불균형 = bid_sum / ask_sum.

        Args:
            depth: 1~10 단계. 정통 스캘핑 권장은 1~2단.

        Returns:
            비율. ask_sum 이 0 이면 0.0 반환 (무한대 방지).
        """
        depth = max(1, min(depth, 10))
        bid_sum = sum(self.bid_qtys[:depth])
        ask_sum = sum(self.ask_qtys[:depth])
        if ask_sum <= 0:
            return 0.0
        return bid_sum / ask_sum

    def spread(self) -> int:
        """최우선 매도 - 최우선 매수 (틱 단위 호가 스프레드)."""
        if self.ask_prices[0] <= 0 or self.bid_prices[0] <= 0:
            return 0
        return self.ask_prices[0] - self.bid_prices[0]

    def best_ask(self) -> int:
        return self.ask_prices[0]

    def best_bid(self) -> int:
        return self.bid_prices[0]


def parse_orderbook(parsed: dict) -> OrderbookSnapshot | None:
    """ws_client `_parse_tick_data` 결과 (type=asking) 를 OrderbookSnapshot 으로 변환."""
    if parsed.get("type") != "asking":
        return None
    try:
        return OrderbookSnapshot(
            ts=datetime.now(KST),
            ask_prices=list(parsed.get("ask_prices") or [0] * 10),
            bid_prices=list(parsed.get("bid_prices") or [0] * 10),
            ask_qtys=list(parsed.get("ask_qtys") or [0] * 10),
            bid_qtys=list(parsed.get("bid_qtys") or [0] * 10),
            total_ask_qty=int(parsed.get("total_ask_qty") or 0),
            total_bid_qty=int(parsed.get("total_bid_qty") or 0),
        )
    except (TypeError, ValueError):
        return None
