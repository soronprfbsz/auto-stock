"""3~7일 스윙 전략 다변형 shadow 백테스트.

웹서치 기반 검증된 후보 5종을 KOSPI 대형주 2년치 일봉으로 동시 백테스트한다.
모든 변형은 동일 자본(거래당 200만원), 동일 거래비용(왕복 0.33%), 동일 timeout(7거래일)
조건에서 비교한다.

변형 목록:
  A) connors_rsi2:    RSI(2)<10 AND close>200SMA  →  close>5SMA OR TP+5%/SL-3% (Connors 고전)
  B) bb_lower_rsi:    close≤BB_lower(20,2σ) AND RSI(14)<35  →  close≥BB_mid OR TP+5%/SL-4%
  C) macd_cross_trend: MACD 신규 골든크로스 AND close>20SMA  →  MACD 데드 OR TP+4%/SL-3%
  D) baseline:        3M perf≥0% AND RSI<30 (jabberw0ckee 원안)  →  RSI≥70 OR TP+3%/SL-5%
  E) kr_reversal:     20일 perf<0 AND RSI<30 (한국 적합 추정)  →  동일 청산

모든 변형 공통:
  - 다음 거래일 시가 진입(look-ahead bias 차단)
  - 52주 신저가 +3% 이내 진입 금지
  - 최대 7거래일 보유 후 종가 강제 청산
  - 거래당 자본 2,000,000원, 정수 주수

실행:
  scp scripts/shadow_multivariant_swing.py ubuntu@<oracle>:/tmp/
  ssh ubuntu@<oracle> \
    "docker cp /tmp/shadow_multivariant_swing.py auto-stock-api:/app/ && \
     docker exec -w /app auto-stock-api python shadow_multivariant_swing.py --universe 100"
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
from typing import Callable

if "/app" not in sys.path:
    sys.path.insert(0, "/app")

import structlog  # noqa: E402

import app.bootstrap  # noqa: E402,F401
from app.domains.stock.master_loader import load_stock_master  # noqa: E402
from app.external.kis.auth import KisAuth  # noqa: E402
from app.external.kis.domestic_stock import KisDomesticStock  # noqa: E402
from app.external.kis.rest_client import KisRestClient  # noqa: E402
from app.worker.trading.strategy.scalping.indicators.bollinger import (
    BollingerBandIndicator,
)  # noqa: E402
from app.worker.trading.strategy.scalping.indicators.macd import MacdIndicator  # noqa: E402
from app.worker.trading.strategy.scalping.indicators.rsi import RsiIndicator  # noqa: E402

logger = structlog.get_logger(__name__)


# ──────────────────────── 상수 ──────────────────────────

DEFAULT_UNIVERSE_SIZE = 100
DEFAULT_LOOKBACK_DAYS = 730
MAX_HOLD_DAYS = 7  # 모든 변형 공통 timeout
CAPITAL_PER_TRADE = 2_000_000
ROUND_TRIP_COST_PCT = 0.0033
NEAR_52W_LOW_FACTOR = 1.03
SMA_LONG_PERIOD = 200
SMA_SHORT_PERIOD = 5
SMA_MID_PERIOD = 20


# ──────────────────────── 데이터 ──────────────────────────


@dataclass
class DailyCandle:
    date: str
    open: int
    high: int
    low: int
    close: int


@dataclass
class Trade:
    variant: str
    stock_code: str
    entry_date: str
    entry_price: int
    quantity: int
    exit_date: str
    exit_price: int
    exit_reason: str
    days_held: int
    gross_pnl_krw: int
    net_pnl_krw: int
    net_pnl_pct: float


@dataclass
class VariantConfig:
    name: str
    label: str
    entry: Callable[..., tuple[bool, dict]]
    take_profit_pct: float
    stop_loss_pct: float
    extra_exit: Callable[..., bool] | None  # 추가 청산 조건 (예: close>5SMA)


@dataclass
class VariantResult:
    name: str
    label: str
    trades: list[Trade] = field(default_factory=list)


# ──────────────────────── 인디케이터 계산 (벡터화) ──────────────────────────


def compute_sma(closes: list[float], period: int) -> list[float | None]:
    out: list[float | None] = [None] * len(closes)
    if len(closes) < period:
        return out
    running = sum(closes[:period])
    out[period - 1] = running / period
    for i in range(period, len(closes)):
        running += closes[i] - closes[i - period]
        out[i] = running / period
    return out


def compute_rsi_series(closes: list[float], period: int) -> list[float | None]:
    indicator = RsiIndicator(period=period)
    out: list[float | None] = [None] * len(closes)
    for i in range(period, len(closes)):
        try:
            result = indicator.calculate(list(reversed(closes[: i + 1])))
            out[i] = result.get("rsi")
        except Exception:
            out[i] = None
    return out


def compute_bollinger_series(
    closes: list[float], period: int = 20, num_std: float = 2.0
):
    bb = BollingerBandIndicator(period=period, num_std=num_std)
    upper: list[float | None] = [None] * len(closes)
    middle: list[float | None] = [None] * len(closes)
    lower: list[float | None] = [None] * len(closes)
    for i in range(period - 1, len(closes)):
        try:
            r = bb.calculate(list(reversed(closes[: i + 1])))
            upper[i] = r.get("upper")
            middle[i] = r.get("middle")
            lower[i] = r.get("lower")
        except Exception:
            pass
    return upper, middle, lower


def compute_macd_series(closes: list[float]):
    macd_ind = MacdIndicator(fast=12, slow=26, signal=9)
    macd_line: list[float | None] = [None] * len(closes)
    signal_line: list[float | None] = [None] * len(closes)
    for i in range(35, len(closes)):  # MACD는 약 26+9 워밍업 필요
        try:
            r = macd_ind.calculate(list(reversed(closes[: i + 1])))
            macd_line[i] = r.get("macd")
            signal_line[i] = r.get("macd_signal")
        except Exception:
            pass
    return macd_line, signal_line


@dataclass
class IndicatorBundle:
    closes: list[float]
    rsi2: list[float | None]
    rsi14: list[float | None]
    sma5: list[float | None]
    sma20: list[float | None]
    sma200: list[float | None]
    bb_upper: list[float | None]
    bb_middle: list[float | None]
    bb_lower: list[float | None]
    macd: list[float | None]
    macd_signal: list[float | None]


def build_indicators(candles: list[DailyCandle]) -> IndicatorBundle:
    closes = [float(c.close) for c in candles]
    sma5 = compute_sma(closes, SMA_SHORT_PERIOD)
    sma20 = compute_sma(closes, SMA_MID_PERIOD)
    sma200 = compute_sma(closes, SMA_LONG_PERIOD)
    rsi2 = compute_rsi_series(closes, 2)
    rsi14 = compute_rsi_series(closes, 14)
    bb_upper, bb_middle, bb_lower = compute_bollinger_series(closes)
    macd, macd_signal = compute_macd_series(closes)
    return IndicatorBundle(
        closes=closes,
        rsi2=rsi2,
        rsi14=rsi14,
        sma5=sma5,
        sma20=sma20,
        sma200=sma200,
        bb_upper=bb_upper,
        bb_middle=bb_middle,
        bb_lower=bb_lower,
        macd=macd,
        macd_signal=macd_signal,
    )


# ──────────────────────── 진입 룰 ──────────────────────────


def _near_52w_low(candles: list[DailyCandle], idx: int) -> bool:
    lookback = min(260, idx + 1)
    lows = [c.low for c in candles[idx - lookback + 1 : idx + 1]]
    if not lows:
        return False
    return candles[idx].close <= min(lows) * NEAR_52W_LOW_FACTOR


def entry_connors_rsi2(
    b: IndicatorBundle, candles: list[DailyCandle], idx: int
) -> tuple[bool, dict]:
    if b.rsi2[idx] is None or b.sma200[idx] is None:
        return False, {}
    if _near_52w_low(candles, idx):
        return False, {"block": "near_52w_low"}
    if b.rsi2[idx] >= 10:
        return False, {"block": "rsi2_high", "rsi2": b.rsi2[idx]}
    if b.closes[idx] <= b.sma200[idx]:
        return False, {"block": "below_sma200"}
    return True, {"rsi2": b.rsi2[idx], "sma200": b.sma200[idx]}


def entry_bb_lower_rsi(
    b: IndicatorBundle, candles: list[DailyCandle], idx: int
) -> tuple[bool, dict]:
    if b.bb_lower[idx] is None or b.rsi14[idx] is None:
        return False, {}
    if _near_52w_low(candles, idx):
        return False, {"block": "near_52w_low"}
    if b.closes[idx] > b.bb_lower[idx]:
        return False, {"block": "above_bb_lower"}
    if b.rsi14[idx] >= 35:
        return False, {"block": "rsi14_high", "rsi14": b.rsi14[idx]}
    return True, {"rsi14": b.rsi14[idx], "bb_lower": b.bb_lower[idx]}


def entry_macd_cross_trend(
    b: IndicatorBundle, candles: list[DailyCandle], idx: int
) -> tuple[bool, dict]:
    if idx < 1 or b.macd[idx] is None or b.macd_signal[idx] is None:
        return False, {}
    if b.macd[idx - 1] is None or b.macd_signal[idx - 1] is None:
        return False, {}
    if _near_52w_low(candles, idx):
        return False, {"block": "near_52w_low"}
    # 신규 골든크로스: 전일 macd<signal, 오늘 macd>=signal
    if not (
        b.macd[idx - 1] < b.macd_signal[idx - 1] and b.macd[idx] >= b.macd_signal[idx]
    ):
        return False, {"block": "no_golden_cross"}
    if b.sma20[idx] is None or b.closes[idx] <= b.sma20[idx]:
        return False, {"block": "below_sma20"}
    return True, {"macd": b.macd[idx], "macd_signal": b.macd_signal[idx]}


def entry_baseline_3m_momentum(
    b: IndicatorBundle, candles: list[DailyCandle], idx: int
) -> tuple[bool, dict]:
    if idx < 65 or b.rsi14[idx] is None:
        return False, {}
    if _near_52w_low(candles, idx):
        return False, {"block": "near_52w_low"}
    if b.rsi14[idx] >= 30:
        return False, {"block": "rsi14_high"}
    price_3m = b.closes[idx - 65]
    if price_3m <= 0:
        return False, {}
    perf_3m = (b.closes[idx] - price_3m) / price_3m
    if perf_3m < 0:
        return False, {"block": "weak_3m"}
    return True, {"rsi14": b.rsi14[idx], "perf_3m": perf_3m}


def entry_kr_reversal_4w(
    b: IndicatorBundle, candles: list[DailyCandle], idx: int
) -> tuple[bool, dict]:
    if idx < 20 or b.rsi14[idx] is None:
        return False, {}
    if _near_52w_low(candles, idx):
        return False, {"block": "near_52w_low"}
    if b.rsi14[idx] >= 30:
        return False, {"block": "rsi14_high"}
    price_20d = b.closes[idx - 20]
    if price_20d <= 0:
        return False, {}
    perf_20d = (b.closes[idx] - price_20d) / price_20d
    if perf_20d >= 0:
        return False, {"block": "not_loser_20d"}
    return True, {"rsi14": b.rsi14[idx], "perf_20d": perf_20d}


# ──────────────────────── 청산 (추가 조건) ──────────────────────────


def exit_close_above_sma5(b: IndicatorBundle, idx: int) -> bool:
    """Connors RSI2 청산 — close가 5일 SMA를 상회하면 종료."""
    if b.sma5[idx] is None:
        return False
    return b.closes[idx] > b.sma5[idx]


def exit_close_above_bb_mid(b: IndicatorBundle, idx: int) -> bool:
    """BB 평균회귀 청산 — close가 20일 SMA(=BB middle) 상회 시 종료."""
    if b.bb_middle[idx] is None:
        return False
    return b.closes[idx] >= b.bb_middle[idx]


def exit_macd_dead_cross(b: IndicatorBundle, idx: int) -> bool:
    """MACD 데드크로스 청산."""
    if idx < 1 or b.macd[idx] is None or b.macd_signal[idx] is None:
        return False
    if b.macd[idx - 1] is None or b.macd_signal[idx - 1] is None:
        return False
    return (
        b.macd[idx - 1] > b.macd_signal[idx - 1] and b.macd[idx] <= b.macd_signal[idx]
    )


def exit_rsi_overbought(b: IndicatorBundle, idx: int) -> bool:
    """RSI(14) ≥ 70 — 기존 jabberw0ckee 평균회귀 완료."""
    return b.rsi14[idx] is not None and b.rsi14[idx] >= 70


# ──────────────────────── 변형 정의 ──────────────────────────


VARIANTS: list[VariantConfig] = [
    VariantConfig(
        "connors_rsi2",
        "Connors RSI2 (RSI(2)<10+SMA200)",
        entry_connors_rsi2,
        0.05,
        -0.03,
        exit_close_above_sma5,
    ),
    VariantConfig(
        "bb_lower_rsi",
        "BB하단+RSI(14)<35",
        entry_bb_lower_rsi,
        0.05,
        -0.04,
        exit_close_above_bb_mid,
    ),
    VariantConfig(
        "macd_cross_trend",
        "MACD 골든크로스+SMA20 추세",
        entry_macd_cross_trend,
        0.04,
        -0.03,
        exit_macd_dead_cross,
    ),
    VariantConfig(
        "baseline_3m_momentum",
        "Baseline (3M모멘텀+RSI<30)",
        entry_baseline_3m_momentum,
        0.03,
        -0.05,
        exit_rsi_overbought,
    ),
    VariantConfig(
        "kr_reversal_4w",
        "KR-Reversal (4주패자+RSI<30)",
        entry_kr_reversal_4w,
        0.03,
        -0.05,
        exit_rsi_overbought,
    ),
]


# ──────────────────────── 청산 시뮬 ──────────────────────────


def simulate_exit(
    b: IndicatorBundle,
    candles: list[DailyCandle],
    entry_idx: int,
    entry_price: int,
    tp_pct: float,
    sl_pct: float,
    extra_exit: Callable[..., bool] | None,
) -> tuple[int, int, str]:
    tp_price = entry_price * (1 + tp_pct)
    sl_price = entry_price * (1 + sl_pct)
    last_idx = min(entry_idx + MAX_HOLD_DAYS, len(candles) - 1)

    for j in range(entry_idx + 1, last_idx + 1):
        c = candles[j]
        hit_sl = c.low <= sl_price
        hit_tp = c.high >= tp_price
        if hit_sl and hit_tp:
            if c.open <= sl_price:
                return j, int(sl_price), "stop_loss"
            if c.open >= tp_price:
                return j, int(tp_price), "take_profit"
            return j, int(sl_price), "stop_loss"  # 보수
        if hit_sl:
            return j, int(sl_price), "stop_loss"
        if hit_tp:
            return j, int(tp_price), "take_profit"
        # 변형별 추가 청산
        if extra_exit and extra_exit(b, j):
            return j, c.close, "rule_exit"
    return last_idx, candles[last_idx].close, "timeout"


def compute_pnl(
    entry_price: int, exit_price: int, quantity: int
) -> tuple[int, int, float]:
    gross = (exit_price - entry_price) * quantity
    cost = int(round((entry_price + exit_price) * quantity * (ROUND_TRIP_COST_PCT / 2)))
    net = gross - cost
    net_pct = net / CAPITAL_PER_TRADE if CAPITAL_PER_TRADE > 0 else 0.0
    return gross, net, net_pct


def simulate_variant(
    variant: VariantConfig,
    b: IndicatorBundle,
    candles: list[DailyCandle],
    stock_code: str,
) -> list[Trade]:
    trades: list[Trade] = []
    i = 35  # 모든 인디케이터 워밍업 후
    while i < len(candles) - 1:
        allow, _ = variant.entry(b, candles, i)
        if not allow:
            i += 1
            continue
        entry_idx = i + 1
        if entry_idx >= len(candles):
            break
        entry_price = candles[entry_idx].open
        if entry_price <= 0:
            i += 1
            continue
        quantity = CAPITAL_PER_TRADE // entry_price
        if quantity <= 0:
            i += 1
            continue
        exit_idx, exit_price, exit_reason = simulate_exit(
            b,
            candles,
            entry_idx,
            entry_price,
            variant.take_profit_pct,
            variant.stop_loss_pct,
            variant.extra_exit,
        )
        gross, net, net_pct = compute_pnl(entry_price, exit_price, quantity)
        trades.append(
            Trade(
                variant=variant.name,
                stock_code=stock_code,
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
            )
        )
        i = exit_idx + 1
    return trades


# ──────────────────────── 메인 ──────────────────────────


async def fetch_candles(
    kis: KisDomesticStock, code: str, start: str, end: str
) -> list[DailyCandle]:
    daily = await kis.get_daily_price_range(
        code, start_date=start, end_date=end, period="D"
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


def variant_report(result: VariantResult) -> dict:
    n = len(result.trades)
    if n == 0:
        return {"name": result.name, "label": result.label, "n": 0}
    wins = sum(1 for t in result.trades if t.net_pnl_krw > 0)
    win_rate = wins / n * 100
    net_total = sum(t.net_pnl_krw for t in result.trades)
    avg_per_trade = net_total / n
    roi_pct = avg_per_trade / CAPITAL_PER_TRADE * 100
    avg_days = sum(t.days_held for t in result.trades) / n
    exit_brk: dict[str, int] = {}
    for t in result.trades:
        exit_brk[t.exit_reason] = exit_brk.get(t.exit_reason, 0) + 1
    if n > 1:
        mean = avg_per_trade
        var = sum((t.net_pnl_krw - mean) ** 2 for t in result.trades) / (n - 1)
        sd = math.sqrt(var)
        sharpe = (mean / sd) if sd > 0 else 0.0
    else:
        sharpe = 0.0
    tp = [t.net_pnl_krw for t in result.trades if t.exit_reason == "take_profit"]
    sl = [t.net_pnl_krw for t in result.trades if t.exit_reason == "stop_loss"]
    return {
        "name": result.name,
        "label": result.label,
        "n": n,
        "win_rate": round(win_rate, 2),
        "net_total_krw": net_total,
        "avg_per_trade_krw": int(avg_per_trade),
        "roi_per_trade_pct": round(roi_pct, 4),
        "avg_days_held": round(avg_days, 2),
        "sharpe_like": round(sharpe, 4),
        "exit_breakdown": exit_brk,
        "tp_avg": int(sum(tp) / len(tp)) if tp else 0,
        "sl_avg": int(sum(sl) / len(sl)) if sl else 0,
    }


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--universe", type=int, default=DEFAULT_UNIVERSE_SIZE)
    parser.add_argument("--start", default=None)
    parser.add_argument("--end", default=None)
    parser.add_argument("--out", default="/tmp/shadow_multivariant_result.json")
    parser.add_argument("--mode", default="mock", choices=["mock", "real"])
    args = parser.parse_args()

    end_date = args.end or datetime.now().strftime("%Y%m%d")
    start_date = args.start or (
        datetime.strptime(end_date, "%Y%m%d") - timedelta(days=DEFAULT_LOOKBACK_DAYS)
    ).strftime("%Y%m%d")
    print(
        f"분석 기간: {start_date} ~ {end_date} / universe={args.universe} / 자본 {CAPITAL_PER_TRADE:,}원/거래"
    )

    from redis.asyncio import from_url

    redis_url = os.getenv("REDIS_URL", "redis://auto-stock-redis:6379/0")
    redis_client = from_url(redis_url, decode_responses=True)
    auth = KisAuth(redis_client=redis_client, mode=args.mode)
    rest_client = KisRestClient(auth)
    kis = KisDomesticStock(rest_client)

    master = await load_stock_master()
    kospi_sorted = sorted(
        [s for s in master if s["market"] == "kospi"], key=lambda x: x["code"]
    )
    universe = kospi_sorted[: args.universe]
    print(f"종목 풀: KOSPI {len(universe)}개")

    results: dict[str, VariantResult] = {
        v.name: VariantResult(name=v.name, label=v.label) for v in VARIANTS
    }
    failures: list[dict] = []

    for idx, item in enumerate(universe):
        code = item["code"]
        if idx > 0:
            await asyncio.sleep(0.3)
        try:
            candles = await fetch_candles(kis, code, start_date, end_date)
            if len(candles) < SMA_LONG_PERIOD + 10:
                failures.append(
                    {"code": code, "reason": "insufficient", "count": len(candles)}
                )
                continue
            b = build_indicators(candles)
            for variant in VARIANTS:
                trades = simulate_variant(variant, b, candles, code)
                results[variant.name].trades.extend(trades)
            if (idx + 1) % 10 == 0:
                counts = " | ".join(
                    f"{v.name}={len(results[v.name].trades)}" for v in VARIANTS
                )
                print(f"  진행 {idx + 1}/{len(universe)}  {counts}")
        except Exception as e:
            failures.append({"code": code, "reason": "error", "err": str(e)[:100]})

    print("\n" + "=" * 90)
    print(
        f"{'변형':<35} {'n':>5} {'승률':>7} {'누적순익':>15} {'ROI/거래':>10} {'평균보유':>9} {'Sharpe':>8}"
    )
    print("=" * 90)
    summaries = [variant_report(results[v.name]) for v in VARIANTS]
    for s in summaries:
        if s.get("n", 0) == 0:
            print(f"{s['label']:<35} {'0':>5}")
            continue
        print(
            f"{s['label']:<35} {s['n']:>5} {s['win_rate']:>6.1f}% {s['net_total_krw']:>15,} "
            f"{s['roi_per_trade_pct']:>+9.3f}% {s['avg_days_held']:>8.1f}d {s['sharpe_like']:>8.3f}"
        )
    print("=" * 90)

    # 상세 (exit 분포·TP/SL 평균)
    print()
    for s in summaries:
        if s.get("n", 0) == 0:
            continue
        print(
            f"  {s['label']}: exit={s['exit_breakdown']}  TP_avg={s['tp_avg']:,}  SL_avg={s['sl_avg']:,}"
        )

    output = {
        "params": {
            "universe": args.universe,
            "start": start_date,
            "end": end_date,
            "max_hold_days": MAX_HOLD_DAYS,
            "capital_per_trade": CAPITAL_PER_TRADE,
            "round_trip_cost_pct": ROUND_TRIP_COST_PCT,
        },
        "summaries": summaries,
        "trades_by_variant": {
            v.name: [asdict(t) for t in results[v.name].trades] for v in VARIANTS
        },
        "failures": failures,
    }
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    print(f"\n결과 저장: {args.out}  (failures={len(failures)})")
    await redis_client.aclose()


if __name__ == "__main__":
    asyncio.run(main())
