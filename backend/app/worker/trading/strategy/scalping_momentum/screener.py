"""MomentumScreener — 당일 유니버스 필터.

architect §9 기반. 단순한 유니버스 필터 레이어만 제공하고, 진입 판정은
EntryRuleEvaluator 가 담당한다. KIS 조회 I/O 는 엔진에서 주입한다.

본 스크리너는 "후보 종목 리스트 + 최소 품질 필터"만 수행한다.
정교한 시세/지표 계산은 엔진 _build_entry_context 로 밀어둔다.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.worker.trading.strategy.scalping_momentum.config import ScreenerConfig


@dataclass
class CandidateQuote:
    """스크리너가 사용하는 종목 시세 스냅샷 (엔진에서 주입)."""

    stock_code: str
    stock_name: str
    current_price: float
    prev_close: float
    volume_today: int
    avg_trading_value_krw: float
    flags: set[str]  # managed/halted/spac/preferred 등
    # 정배열 플래그 (엔진에서 미리 계산해 주입)
    ma_aligned: bool


class MomentumScreener:
    """당일 유니버스 필터. scan() 은 후보 리스트를 받아 적합한 종목만 반환."""

    def __init__(self, config: ScreenerConfig) -> None:
        self._cfg = config
        self._excluded: set[str] = set(config.exclude_flags)

    def filter(self, candidates: list[CandidateQuote]) -> list[CandidateQuote]:
        """PM G3 로 섹터 필터 없음. 동적 필터만 적용."""
        dyn = self._cfg.dynamic_filter
        filtered: list[CandidateQuote] = []

        for cand in candidates:
            # 1. 제외 플래그 (관리종목/거래정지 등)
            if cand.flags & self._excluded:
                continue

            # 2. 평균 거래대금 (유동성 필터)
            if cand.avg_trading_value_krw < self._cfg.min_avg_trading_value_krw:
                continue

            # 3. 전일 대비 등락률
            if cand.prev_close <= 0:
                continue
            change_pct = (cand.current_price - cand.prev_close) / cand.prev_close
            if change_pct < dyn.price_vs_prev_close_min_pct:
                continue
            if change_pct > dyn.price_vs_prev_close_max_pct:
                continue

            # 4. 정배열
            if dyn.require_ma_alignment and not cand.ma_aligned:
                continue

            # 5. 섹터 모멘텀 — PM G3 로 스킵 (향후 섹터 ETF 매핑 추가 시 재활성)

            filtered.append(cand)
            if len(filtered) >= self._cfg.universe_size:
                break

        return filtered
