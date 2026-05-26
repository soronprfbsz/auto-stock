"""한국 시장 적합 변형(단기 reversal) shadow 시뮬레이션.

기존 swing_rsi_momentum 전략은 jabberw0ckee 미국 전략(고성과 모멘텀 + RSI<30 평균회귀)을
국내 적용한 것이나 학술 연구는 한국 시장에서 전통 모멘텀 효과 음(-) 또는 부재를 보고한다.

이 스크립트는 **단기 reversal 변형**을 백테스트형 shadow로 시뮬:
  진입: 4주(20거래일) 수익률 < 0  AND  RSI(14) < 30  AND  52주 신저가 -3% 외
  청산: +3% TP / -5% SL / RSI≥70 / 10거래일 timeout
  거래당 자본: 200만원 (정수 주수, 잔여는 미사용)
  수수료·세금: 매수+매도 0.33% 차감(단순화: 0.015%×2 + 거래세 0.20% + 슬리피지 약 0.10%)

baseline(기존 가설)도 같이 돌려 비교한다.

운영 컨테이너에서 실행:
  scp scripts/shadow_swing_kr_reversal.py ubuntu@<oracle>:/tmp/
  ssh ubuntu@<oracle> \
    "docker cp /tmp/shadow_swing_kr_reversal.py auto-stock-api:/app/ && \
     docker exec -w /app auto-stock-api python shadow_swing_kr_reversal.py"

옵션:
  --universe N      KOSPI 마스터 상위 N개 (기본 200)
  --start YYYYMMDD  시뮬 시작일 (기본 730일 전)
  --end YYYYMMDD    시뮬 종료일 (기본 오늘)
  --max-hold-days N TP/SL 미충족 시 강제 청산까지 거래일 수 (기본 10)
  --capital KRW     거래당 자본 (기본 2_000_000)

한계:
  ① KIS get_daily_price_range 호출량(N종목 × 1) — 200~300종목이면 5분 이내.
  ② 시가 매수 가정(다음날 시가). 실제 진입 슬리피지는 추가 부담.
  ③ 동시 보유 한도 없음(이론적 자본 무한). 실거래는 max_holdings 제약.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from typing import Optional

# /app 컨테이너 경로 추가 (외부 실행 호환)
if "/app" not in sys.path:
    sys.path.insert(0, "/app")

import structlog  # noqa: E402

import app.bootstrap  # noqa: E402,F401
from app.common.database import async_session_factory  # noqa: E402
from app.domains.stock.master_loader import load_stock_master  # noqa: E402
from app.external.kis.auth import KisAuth  # noqa: E402
from app.external.kis.domestic_stock import KisDomesticStock  # noqa: E402
from app.external.kis.rest_client import KisRestClient  # noqa: E402
from app.worker.trading.strategy.scalping.indicators.rsi import RsiIndicator  # noqa: E402

logger = structlog.get_logger(__name__)


# ──────────────────────── 상수 ──────────────────────────

DEFAULT_UNIVERSE_SIZE = 200
DEFAULT_LOOKBACK_DAYS = 730
DEFAULT_MAX_HOLD_DAYS = 10
DEFAULT_CAPITAL_PER_TRADE = 2_000_000  # 200만원
RSI_PERIOD = 14
REVERSAL_LOOKBACK_DAYS = 20  # 단기 reversal: 4주
RSI_OVERSOLD_THRESHOLD = 30.0
RSI_OVERBOUGHT_EXIT = 70.0
TAKE_PROFIT_PCT = 0.03
STOP_LOSS_PCT = -0.05
NEAR_52W_LOW_PCT = 1.03  # 52주 저가 +3% 이내면 진입 금지
ROUND_TRIP_COST_PCT = 0.0033  # 수수료(0.03%) + 거래세(0.20%) + 슬리피지(0.10%) 추정

# baseline 비교용(기존 jabberw0ckee 가설)
BASELINE_MIN_3M_PERF = 0.0  # 3개월 수익률 ≥ 0% (모멘텀)


# ──────────────────────── 데이터 클래스 ──────────────────────────


@dataclass
class DailyCandle:
    date: str  # YYYYMMDD
    open: int
    high: int
    low: int
    close: int


@dataclass
class Trade:
    stock_code: str
    variant: str  # "kr_reversal" or "baseline_momentum"
    entry_date: str
    entry_price: int
    quantity: int
    exit_date: str
    exit_price: int
    exit_reason: str  # "take_profit"|"stop_loss"|"rsi_exit"|"timeout"
    days_held: int
    gross_pnl_krw: int  # 수수료/세금 전
    net_pnl_krw: int  # 수수료/세금 차감 후
    net_pnl_pct: float  # 자본 대비
    rsi_at_entry: float
    perf_20d_at_entry: float


@dataclass
class VariantStats:
    variant: str
    trades: list[Trade] = field(default_factory=list)

    @property
    def total_count(self) -> int:
        return len(self.trades)

    @property
    def wins(self) -> int:
        return sum(1 for t in self.trades if t.net_pnl_krw > 0)

    @property
    def win_rate(self) -> float:
        return (self.wins / self.total_count * 100) if self.total_count else 0.0

    @property
    def total_pnl_krw(self) -> int:
        return sum(t.net_pnl_krw for t in self.trades)

    @property
    def avg_pnl_pct(self) -> float:
        if not self.trades:
            return 0.0
        return sum(t.net_pnl_pct for t in self.trades) / self.total_count

    @property
    def avg_days_held(self) -> float:
        if not self.trades:
            return 0.0
        return sum(t.days_held for t in self.trades) / self.total_count

    def exit_breakdown(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for t in self.trades:
            out[t.exit_reason] = out.get(t.exit_reason, 0) + 1
        return out


# ──────────────────────── 핵심 로직 ──────────────────────────


def compute_rsi_series(
    closes: list[float], period: int = RSI_PERIOD
) -> list[Optional[float]]:
    """일봉 closes(과거→현재 순)에서 RSI 시리즈 계산."""
    out: list[Optional[float]] = [None] * len(closes)
    indicator = RsiIndicator(period=period)
    for i in range(period, len(closes)):
        # 인디케이터는 최신→과거 순 입력
        window = list(reversed(closes[: i + 1]))
        try:
            result = indicator.calculate(window)
            out[i] = result.get("rsi")
        except Exception:
            out[i] = None
    return out


def evaluate_entry_signal(
    candles: list[DailyCandle],
    rsi_series: list[Optional[float]],
    idx: int,
    variant: str,
) -> tuple[bool, str, dict]:
    """idx 시점 진입 가능 여부 평가. (allow, reason, debug_info)"""
    if idx < REVERSAL_LOOKBACK_DAYS or idx >= len(candles):
        return False, "insufficient_history", {}

    rsi = rsi_series[idx]
    if rsi is None:
        return False, "rsi_missing", {}
    if rsi >= RSI_OVERSOLD_THRESHOLD:
        return False, "rsi_not_oversold", {"rsi": rsi}

    current_price = candles[idx].close
    price_20d = candles[idx - REVERSAL_LOOKBACK_DAYS].close
    perf_20d = (current_price - price_20d) / price_20d if price_20d > 0 else 0.0

    # 52주 신저가 근처 제외
    lookback_52w = min(260, idx + 1)
    lows = [c.low for c in candles[idx - lookback_52w + 1 : idx + 1]]
    week52_low = min(lows) if lows else current_price
    if current_price <= week52_low * NEAR_52W_LOW_PCT:
        return False, "near_52w_low", {"price": current_price, "low52w": week52_low}

    # 변형별 모멘텀 게이트
    if variant == "kr_reversal":
        # 한국 적합 변형: 4주 underperformer
        if perf_20d >= 0:
            return False, "not_loser_20d", {"perf_20d": perf_20d}
    else:  # baseline_momentum: 3M 수익률 ≥ 0
        if idx < 65:
            return False, "insufficient_history_3m", {}
        price_3m = candles[idx - 65].close
        perf_3m = (current_price - price_3m) / price_3m if price_3m > 0 else 0.0
        if perf_3m < BASELINE_MIN_3M_PERF:
            return False, "weak_3m_momentum", {"perf_3m": perf_3m}

    return True, "ok", {"rsi": rsi, "perf_20d": perf_20d}


def simulate_exit(
    candles: list[DailyCandle],
    rsi_series: list[Optional[float]],
    entry_idx: int,
    entry_price: int,
    max_hold_days: int,
) -> tuple[int, int, str]:
    """entry_idx의 다음날 entry_price로 진입 → 청산까지 시뮬.

    Returns: (exit_idx, exit_price, exit_reason)
    """
    tp_price = entry_price * (1 + TAKE_PROFIT_PCT)
    sl_price = entry_price * (1 + STOP_LOSS_PCT)
    last_idx = min(entry_idx + 1 + max_hold_days, len(candles) - 1)

    for j in range(entry_idx + 1, last_idx + 1):
        c = candles[j]
        # 일중 TP/SL 우선 충족 가정 (보수: SL 우선 — 동일 일 둘 다 충족 시 손실로 카운트)
        hit_sl = c.low <= sl_price
        hit_tp = c.high >= tp_price
        if hit_sl and hit_tp:
            # 시가가 SL 아래/TP 위에 있는지로 우선순위 결정
            if c.open <= sl_price:
                return j, int(sl_price), "stop_loss"
            if c.open >= tp_price:
                return j, int(tp_price), "take_profit"
            # 명확치 않으면 보수적으로 SL 우선
            return j, int(sl_price), "stop_loss"
        if hit_sl:
            return j, int(sl_price), "stop_loss"
        if hit_tp:
            return j, int(tp_price), "take_profit"
        # RSI 평균회귀 완료
        rsi = rsi_series[j]
        if rsi is not None and rsi >= RSI_OVERBOUGHT_EXIT:
            return j, c.close, "rsi_exit"

    # 강제 청산
    return last_idx, candles[last_idx].close, "timeout"


def compute_trade_pnl(
    entry_price: int, exit_price: int, quantity: int, capital: int
) -> tuple[int, int, float]:
    """수수료·세금 차감 net P&L 계산. Returns: (gross, net, net_pct)"""
    gross = (exit_price - entry_price) * quantity
    cost = int(round((entry_price + exit_price) * quantity * (ROUND_TRIP_COST_PCT / 2)))
    net = gross - cost
    net_pct = net / capital if capital > 0 else 0.0
    return gross, net, net_pct


async def fetch_daily_candles(
    kis: KisDomesticStock,
    stock_code: str,
    start_date: str,
    end_date: str,
) -> list[DailyCandle]:
    """KIS get_daily_price_range로 일봉 fetch.

    rate limit: 종목 간 0.3초 sleep을 외부에서 처리.
    """
    daily = await kis.get_daily_price_range(
        stock_code, start_date=start_date, end_date=end_date, period="D"
    )
    return [
        DailyCandle(
            date=d.date,
            open=d.open_price,
            high=d.high_price,
            low=d.low_price,
            close=d.close_price,
        )
        for d in daily
        if d.close_price > 0
    ]


async def simulate_for_stock(
    candles: list[DailyCandle],
    stock_code: str,
    max_hold_days: int,
    capital_per_trade: int,
    variant: str,
) -> list[Trade]:
    """단일 종목의 매 거래일에 신호 평가·진입·청산 시뮬.

    같은 종목이 여러 번 진입 가능하나, 진입 중에는 추가 진입 금지(holding overlap 차단).
    """
    if len(candles) < REVERSAL_LOOKBACK_DAYS + 5:
        return []
    closes = [float(c.close) for c in candles]
    rsi_series = compute_rsi_series(closes)
    trades: list[Trade] = []

    i = 0
    while i < len(candles) - 1:
        allow, _, info = evaluate_entry_signal(candles, rsi_series, i, variant)
        if not allow:
            i += 1
            continue
        # 진입은 다음 거래일 시가
        entry_idx = i + 1
        if entry_idx >= len(candles):
            break
        entry_price = candles[entry_idx].open
        if entry_price <= 0:
            i += 1
            continue
        quantity = capital_per_trade // entry_price
        if quantity <= 0:
            i += 1
            continue
        exit_idx, exit_price, exit_reason = simulate_exit(
            candles, rsi_series, entry_idx, entry_price, max_hold_days
        )
        gross, net, net_pct = compute_trade_pnl(
            entry_price, exit_price, quantity, capital_per_trade
        )
        trades.append(
            Trade(
                stock_code=stock_code,
                variant=variant,
                entry_date=candles[entry_idx].date,
                entry_price=entry_price,
                quantity=quantity,
                exit_date=candles[exit_idx].date,
                exit_price=exit_price,
                exit_reason=exit_reason,
                days_held=exit_idx - entry_idx,
                gross_pnl_krw=gross,
                net_pnl_krw=net,
                net_pnl_pct=net_pct,
                rsi_at_entry=info.get("rsi", 0.0),
                perf_20d_at_entry=info.get("perf_20d", 0.0),
            )
        )
        # 청산 다음 거래일부터 재평가
        i = exit_idx + 1
    return trades


# ──────────────────────── 진입점 ──────────────────────────


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--universe", type=int, default=DEFAULT_UNIVERSE_SIZE)
    parser.add_argument("--start", default=None, help="YYYYMMDD")
    parser.add_argument("--end", default=None, help="YYYYMMDD")
    parser.add_argument("--max-hold-days", type=int, default=DEFAULT_MAX_HOLD_DAYS)
    parser.add_argument("--capital", type=int, default=DEFAULT_CAPITAL_PER_TRADE)
    parser.add_argument("--out", default="/tmp/shadow_swing_kr_reversal_result.json")
    parser.add_argument("--mode", default="mock", choices=["mock", "real"])
    args = parser.parse_args()

    end_date = args.end or datetime.now().strftime("%Y%m%d")
    start_date = args.start or (
        datetime.strptime(end_date, "%Y%m%d") - timedelta(days=DEFAULT_LOOKBACK_DAYS)
    ).strftime("%Y%m%d")

    print(
        f"분석 기간: {start_date} ~ {end_date} / universe={args.universe} / capital={args.capital:,}원"
    )

    # KIS 인증
    from redis.asyncio import from_url

    redis_url = os.getenv("REDIS_URL", "redis://auto-stock-redis:6379/0")
    redis_client = from_url(redis_url, decode_responses=True)
    auth = KisAuth(redis_client=redis_client, mode=args.mode)
    rest_client = KisRestClient(auth)
    kis = KisDomesticStock(rest_client)

    # 종목 풀: KOSPI 마스터 상위 N개(코드 정렬 — 대형주 proxy, 기존 rsi_scan_service와 동일)
    master = await load_stock_master()
    kospi_sorted = sorted(
        [s for s in master if s["market"] == "kospi"],
        key=lambda x: x["code"],
    )
    universe = kospi_sorted[: args.universe]
    print(f"종목 풀: KOSPI {len(universe)}개 (KIS 마스터 코드순)")

    kr_stats = VariantStats(variant="kr_reversal")
    baseline_stats = VariantStats(variant="baseline_momentum")
    failures: list[dict] = []

    for idx, item in enumerate(universe):
        code = item["code"]
        name = item["name"]
        if idx > 0:
            await asyncio.sleep(0.3)  # KIS rate limit
        try:
            candles = await fetch_daily_candles(kis, code, start_date, end_date)
            if len(candles) < 30:
                failures.append(
                    {
                        "code": code,
                        "name": name,
                        "reason": "insufficient_candles",
                        "count": len(candles),
                    }
                )
                continue
            kr_trades = await simulate_for_stock(
                candles, code, args.max_hold_days, args.capital, "kr_reversal"
            )
            base_trades = await simulate_for_stock(
                candles, code, args.max_hold_days, args.capital, "baseline_momentum"
            )
            kr_stats.trades.extend(kr_trades)
            baseline_stats.trades.extend(base_trades)
            if (idx + 1) % 20 == 0:
                print(
                    f"  진행 {idx + 1}/{len(universe)} | kr={kr_stats.total_count} base={baseline_stats.total_count}"
                )
        except Exception as e:
            failures.append(
                {
                    "code": code,
                    "name": name,
                    "reason": "fetch_error",
                    "error": str(e)[:120],
                }
            )

    # ─── 결과 출력 ───
    def report(stats: VariantStats, label: str) -> dict:
        net_total = stats.total_pnl_krw
        n = stats.total_count
        avg_per_trade = (net_total / n) if n else 0
        exit_brk = stats.exit_breakdown()
        roi_per_trade_pct = (
            (avg_per_trade / args.capital * 100) if args.capital > 0 else 0.0
        )
        # 단순 Sharpe 근사: 평균/표준편차
        if n > 1:
            mean = avg_per_trade
            var = sum((t.net_pnl_krw - mean) ** 2 for t in stats.trades) / (n - 1)
            sd = math.sqrt(var)
            sharpe = (mean / sd) if sd > 0 else 0.0
        else:
            sharpe = 0.0
        print()
        print(f"━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")
        print(f"  [{label}]  n={n} 승률={stats.win_rate:.1f}%")
        print(f"  순손익(누적)   {net_total:>15,}원")
        print(
            f"  평균/거래       {int(avg_per_trade):>15,}원  ({roi_per_trade_pct:+.3f}% / 거래 자본)"
        )
        print(f"  평균 보유일     {stats.avg_days_held:.1f}거래일")
        print(f"  Sharpe-like     {sharpe:.3f}")
        print(f"  exit 분포       {exit_brk}")
        return {
            "label": label,
            "n": n,
            "win_rate": round(stats.win_rate, 2),
            "net_total_krw": net_total,
            "avg_per_trade_krw": int(avg_per_trade),
            "roi_per_trade_pct": round(roi_per_trade_pct, 4),
            "avg_days_held": round(stats.avg_days_held, 2),
            "sharpe_like": round(sharpe, 4),
            "exit_breakdown": exit_brk,
        }

    kr_summary = report(kr_stats, "한국적합변형 (4주패자+RSI<30)")
    base_summary = report(baseline_stats, "기존가설 (3M모멘텀+RSI<30)")

    # 월별 분포
    def monthly_pnl(stats: VariantStats) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for t in stats.trades:
            ym = t.entry_date[:6]
            d = out.setdefault(ym, {"count": 0, "wins": 0, "pnl": 0})
            d["count"] += 1
            d["pnl"] += t.net_pnl_krw
            if t.net_pnl_krw > 0:
                d["wins"] += 1
        return out

    print()
    print("━━━━━━ 월별 분포 (kr_reversal) ━━━━━━")
    for ym, d in sorted(monthly_pnl(kr_stats).items()):
        wr = d["wins"] / d["count"] * 100 if d["count"] else 0
        print(
            f"  {ym[:4]}-{ym[4:6]}  n={d['count']:>3} 승률={wr:>5.1f}%  순익={d['pnl']:>12,}원"
        )

    # 저장
    output = {
        "params": {
            "universe": args.universe,
            "start": start_date,
            "end": end_date,
            "max_hold_days": args.max_hold_days,
            "capital_per_trade": args.capital,
            "round_trip_cost_pct": ROUND_TRIP_COST_PCT,
        },
        "kr_reversal": {
            "summary": kr_summary,
            "trades": [asdict(t) for t in kr_stats.trades],
        },
        "baseline_momentum": {
            "summary": base_summary,
            "trades": [asdict(t) for t in baseline_stats.trades],
        },
        "monthly_pnl_kr": monthly_pnl(kr_stats),
        "failures": failures,
    }
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    print(f"\n결과 저장: {args.out}  (failures={len(failures)})")
    await redis_client.aclose()


if __name__ == "__main__":
    asyncio.run(main())
