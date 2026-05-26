"""VPVR(마루퐁) + MA20 눌림목(주린맵) + BB+RSI 3변형 shadow 백테스트.

웹문서 기반 검증된 후보를 KOSPI 대형주 일봉으로 백테스트한다.
공통 조건: 거래당 자본 200만원, 왕복비용 0.33%, 다음 거래일 시가 진입(look-ahead 차단),
          52주 신저가 +3% 이내 진입 금지.

변형:
  1) vpvr_val_reversal:  종가가 VAL ±1.5% AND 종가>전일종가
                         → POC 도달 OR +5% TP / VAL×0.97 SL / 7일 timeout
  2) ma20_pullback:      종가가 MA20 ±2% AND 양봉(close>prev_close)
                         AND 일중 거래량>20일평균×1.3
                         → +10% TP / -5% SL / 10일 timeout
  3) bb_lower_rsi:       close≤BB하단(20,2σ) AND RSI(14)<35
                         → BB중간 OR +5% TP / -4% SL / 7일 timeout

VPVR 계산:
  - lookback 60거래일 일봉 high·low로 가격 범위
  - 50개 bin으로 분할, 각 bin의 누적 거래량 = 일봉 volume을 high~low 사이에 균등 분배
  - POC = max volume bin의 가격 중간값
  - VA(Value Area) = POC부터 양옆 확장해 누적 거래량 ≥ 전체×70% 도달까지
  - VAH = VA 최상단 bin upper, VAL = VA 최하단 bin lower

실행:
  scp scripts/shadow_vpvr_strategies.py ubuntu@<oracle>:/tmp/
  ssh ubuntu@<oracle> "docker cp /tmp/shadow_vpvr_strategies.py auto-stock-api:/app/ && \
     docker exec -w /app auto-stock-api python shadow_vpvr_strategies.py --universe 100"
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
from app.worker.trading.strategy.scalping.indicators.rsi import RsiIndicator  # noqa: E402

logger = structlog.get_logger(__name__)

# ──────────────────────── 상수 ──────────────────────────

DEFAULT_UNIVERSE_SIZE = 100
DEFAULT_LOOKBACK_DAYS = 730
CAPITAL_PER_TRADE = 2_000_000
ROUND_TRIP_COST_PCT = 0.0033
NEAR_52W_LOW_FACTOR = 1.03

VPVR_LOOKBACK = 60
VPVR_BINS = 50
VPVR_VALUE_AREA_PCT = 0.70

MA20_PERIOD = 20
VOL_AVG_PERIOD = 20


# ──────────────────────── 데이터 ──────────────────────────


@dataclass
class DailyCandle:
    date: str
    open: int
    high: int
    low: int
    close: int
    volume: int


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
    net_pnl_krw: int
    net_pnl_pct: float


@dataclass
class VariantResult:
    name: str
    label: str
    trades: list[Trade] = field(default_factory=list)


@dataclass
class VpvrLevels:
    poc: float
    vah: float
    val: float


# ──────────────────────── 인디케이터 ──────────────────────────


def compute_sma(values: list[float], period: int) -> list[float | None]:
    out: list[float | None] = [None] * len(values)
    if len(values) < period:
        return out
    running = sum(values[:period])
    out[period - 1] = running / period
    for i in range(period, len(values)):
        running += values[i] - values[i - period]
        out[i] = running / period
    return out


def compute_rsi_series(closes: list[float], period: int) -> list[float | None]:
    indicator = RsiIndicator(period=period)
    out: list[float | None] = [None] * len(closes)
    for i in range(period, len(closes)):
        try:
            r = indicator.calculate(list(reversed(closes[: i + 1])))
            out[i] = r.get("rsi")
        except Exception:
            out[i] = None
    return out


def compute_bollinger(closes: list[float], period: int = 20, num_std: float = 2.0):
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


def compute_vpvr(candles: list[DailyCandle], end_idx: int) -> VpvrLevels | None:
    """end_idx 직전 VPVR_LOOKBACK 일봉으로 POC·VAH·VAL 계산."""
    if end_idx < VPVR_LOOKBACK:
        return None
    window = candles[end_idx - VPVR_LOOKBACK : end_idx]
    if not window:
        return None
    price_min = min(c.low for c in window)
    price_max = max(c.high for c in window)
    if price_max <= price_min:
        return None

    bin_size = (price_max - price_min) / VPVR_BINS
    if bin_size <= 0:
        return None
    bin_volumes = [0.0] * VPVR_BINS

    # 각 일봉의 volume을 high~low 사이 bin에 균등 분배
    for c in window:
        low_idx = max(0, int((c.low - price_min) / bin_size))
        high_idx = min(VPVR_BINS - 1, int((c.high - price_min) / bin_size))
        span = high_idx - low_idx + 1
        if span <= 0:
            continue
        share = c.volume / span
        for b in range(low_idx, high_idx + 1):
            bin_volumes[b] += share

    total_vol = sum(bin_volumes)
    if total_vol <= 0:
        return None

    poc_bin = bin_volumes.index(max(bin_volumes))
    # Value Area 확장: POC부터 양옆 더 큰 쪽 누적해서 70% 도달
    accumulated = bin_volumes[poc_bin]
    target = total_vol * VPVR_VALUE_AREA_PCT
    lo = poc_bin
    hi = poc_bin
    while accumulated < target and (lo > 0 or hi < VPVR_BINS - 1):
        left_vol = bin_volumes[lo - 1] if lo > 0 else -1
        right_vol = bin_volumes[hi + 1] if hi < VPVR_BINS - 1 else -1
        if left_vol >= right_vol and left_vol >= 0:
            lo -= 1
            accumulated += bin_volumes[lo]
        elif right_vol >= 0:
            hi += 1
            accumulated += bin_volumes[hi]
        else:
            break

    poc = price_min + (poc_bin + 0.5) * bin_size
    val = price_min + lo * bin_size
    vah = price_min + (hi + 1) * bin_size
    return VpvrLevels(poc=poc, vah=vah, val=val)


@dataclass
class IndicatorBundle:
    closes: list[float]
    volumes: list[int]
    rsi14: list[float | None]
    sma20: list[float | None]
    vol_avg20: list[float | None]
    bb_upper: list[float | None]
    bb_middle: list[float | None]
    bb_lower: list[float | None]


def build_indicators(candles: list[DailyCandle]) -> IndicatorBundle:
    closes = [float(c.close) for c in candles]
    volumes = [c.volume for c in candles]
    sma20 = compute_sma(closes, MA20_PERIOD)
    vol_avg20 = compute_sma([float(v) for v in volumes], VOL_AVG_PERIOD)
    rsi14 = compute_rsi_series(closes, 14)
    bb_upper, bb_middle, bb_lower = compute_bollinger(closes)
    return IndicatorBundle(
        closes, volumes, rsi14, sma20, vol_avg20, bb_upper, bb_middle, bb_lower
    )


# ──────────────────────── 진입 룰 ──────────────────────────


def _near_52w_low(candles: list[DailyCandle], idx: int) -> bool:
    lookback = min(260, idx + 1)
    lows = [c.low for c in candles[idx - lookback + 1 : idx + 1]]
    return bool(lows) and candles[idx].close <= min(lows) * NEAR_52W_LOW_FACTOR


def entry_vpvr_val_reversal(
    b: IndicatorBundle, candles: list[DailyCandle], idx: int
) -> tuple[bool, dict]:
    if idx < VPVR_LOOKBACK + 1:
        return False, {}
    if _near_52w_low(candles, idx):
        return False, {"block": "near_52w_low"}
    vpvr = compute_vpvr(candles, idx)
    if vpvr is None:
        return False, {}
    close = candles[idx].close
    prev_close = candles[idx - 1].close
    # 종가가 VAL ±1.5% 범위
    if abs(close - vpvr.val) / vpvr.val > 0.015:
        return False, {"block": "not_near_val"}
    # 반등 확인: 종가 > 전일 종가
    if close <= prev_close:
        return False, {"block": "no_rebound"}
    return True, {"poc": vpvr.poc, "vah": vpvr.vah, "val": vpvr.val}


def entry_ma20_pullback(
    b: IndicatorBundle, candles: list[DailyCandle], idx: int
) -> tuple[bool, dict]:
    if idx < 1 or b.sma20[idx] is None or b.vol_avg20[idx] is None:
        return False, {}
    if _near_52w_low(candles, idx):
        return False, {"block": "near_52w_low"}
    sma20 = b.sma20[idx]
    close = candles[idx].close
    prev_close = candles[idx - 1].close
    # MA20 ±2% 범위
    if abs(close - sma20) / sma20 > 0.02:
        return False, {"block": "not_near_ma20"}
    # 양봉 반등
    if close <= prev_close:
        return False, {"block": "no_rebound"}
    # 거래량 20일 평균 ×1.3
    if candles[idx].volume < b.vol_avg20[idx] * 1.3:
        return False, {"block": "low_volume"}
    return True, {"sma20": sma20}


def entry_bb_lower_rsi(
    b: IndicatorBundle, candles: list[DailyCandle], idx: int
) -> tuple[bool, dict]:
    if b.bb_lower[idx] is None or b.rsi14[idx] is None:
        return False, {}
    if _near_52w_low(candles, idx):
        return False, {"block": "near_52w_low"}
    close = candles[idx].close
    if close > b.bb_lower[idx]:
        return False, {"block": "above_bb_lower"}
    if b.rsi14[idx] >= 35:
        return False, {"block": "rsi14_high"}
    return True, {"bb_lower": b.bb_lower[idx], "rsi14": b.rsi14[idx]}


# ──────────────────────── 청산 시뮬 ──────────────────────────


@dataclass
class VariantSpec:
    name: str
    label: str
    entry_fn: Callable[..., tuple[bool, dict]]
    take_profit_pct: float
    stop_loss_pct: float
    max_hold_days: int
    custom_tp_levels: bool = False  # vpvr: POC/VAH 사용 / ma20: BB중간 무관


def simulate_exit_simple(
    candles: list[DailyCandle],
    entry_idx: int,
    entry_price: int,
    tp_pct: float,
    sl_pct: float,
    max_hold_days: int,
) -> tuple[int, int, str]:
    tp_price = entry_price * (1 + tp_pct)
    sl_price = entry_price * (1 + sl_pct)
    last_idx = min(entry_idx + max_hold_days, len(candles) - 1)
    for j in range(entry_idx + 1, last_idx + 1):
        c = candles[j]
        hit_sl = c.low <= sl_price
        hit_tp = c.high >= tp_price
        if hit_sl and hit_tp:
            if c.open <= sl_price:
                return j, int(sl_price), "stop_loss"
            if c.open >= tp_price:
                return j, int(tp_price), "take_profit"
            return j, int(sl_price), "stop_loss"
        if hit_sl:
            return j, int(sl_price), "stop_loss"
        if hit_tp:
            return j, int(tp_price), "take_profit"
    return last_idx, candles[last_idx].close, "timeout"


def simulate_exit_vpvr(
    candles: list[DailyCandle],
    entry_idx: int,
    entry_price: int,
    poc: float,
    sl_price: float,
    max_hold_days: int,
) -> tuple[int, int, str]:
    """VPVR 청산: POC 도달 OR +5% TP / VAL×0.97 SL / max_hold."""
    tp_price = entry_price * 1.05  # +5% 캡
    last_idx = min(entry_idx + max_hold_days, len(candles) - 1)
    for j in range(entry_idx + 1, last_idx + 1):
        c = candles[j]
        hit_sl = c.low <= sl_price
        hit_poc = (
            c.high >= poc and poc > entry_price
        )  # POC가 진입가보다 위에 있어야 익절 의미
        hit_tp = c.high >= tp_price
        if hit_sl:
            return j, int(sl_price), "stop_loss"
        if hit_poc:
            return j, int(poc), "poc_target"
        if hit_tp:
            return j, int(tp_price), "take_profit"
    return last_idx, candles[last_idx].close, "timeout"


def simulate_exit_bb(
    b: IndicatorBundle,
    candles: list[DailyCandle],
    entry_idx: int,
    entry_price: int,
    max_hold_days: int,
) -> tuple[int, int, str]:
    """BB 청산: BB중간 도달 OR +5% TP / -4% SL / max_hold."""
    tp_price = entry_price * 1.05
    sl_price = entry_price * 0.96
    last_idx = min(entry_idx + max_hold_days, len(candles) - 1)
    for j in range(entry_idx + 1, last_idx + 1):
        c = candles[j]
        hit_sl = c.low <= sl_price
        hit_tp = c.high >= tp_price
        bb_mid = b.bb_middle[j]
        hit_bb = bb_mid is not None and c.high >= bb_mid and bb_mid > entry_price
        if hit_sl:
            return j, int(sl_price), "stop_loss"
        if hit_tp:
            return j, int(tp_price), "take_profit"
        if hit_bb:
            return j, int(bb_mid), "bb_mid_target"
    return last_idx, candles[last_idx].close, "timeout"


def compute_pnl(entry_price: int, exit_price: int, quantity: int) -> tuple[int, float]:
    gross = (exit_price - entry_price) * quantity
    cost = int(round((entry_price + exit_price) * quantity * (ROUND_TRIP_COST_PCT / 2)))
    net = gross - cost
    net_pct = net / CAPITAL_PER_TRADE if CAPITAL_PER_TRADE > 0 else 0.0
    return net, net_pct


def simulate_variant(
    name: str, b: IndicatorBundle, candles: list[DailyCandle], stock_code: str
) -> list[Trade]:
    trades: list[Trade] = []
    i = max(VPVR_LOOKBACK + 1, 20)
    while i < len(candles) - 1:
        if name == "vpvr_val_reversal":
            allow, info = entry_vpvr_val_reversal(b, candles, i)
            max_hold = 7
        elif name == "ma20_pullback":
            allow, info = entry_ma20_pullback(b, candles, i)
            max_hold = 10
        elif name == "bb_lower_rsi":
            allow, info = entry_bb_lower_rsi(b, candles, i)
            max_hold = 7
        else:
            raise ValueError(f"unknown variant {name}")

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

        if name == "vpvr_val_reversal":
            sl_price = info["val"] * 0.97
            exit_idx, exit_price, exit_reason = simulate_exit_vpvr(
                candles, entry_idx, entry_price, info["poc"], sl_price, max_hold
            )
        elif name == "ma20_pullback":
            exit_idx, exit_price, exit_reason = simulate_exit_simple(
                candles, entry_idx, entry_price, 0.10, -0.05, max_hold
            )
        else:  # bb_lower_rsi
            exit_idx, exit_price, exit_reason = simulate_exit_bb(
                b, candles, entry_idx, entry_price, max_hold
            )

        net, net_pct = compute_pnl(entry_price, exit_price, quantity)
        trades.append(
            Trade(
                variant=name,
                stock_code=stock_code,
                entry_date=candles[entry_idx].date,
                entry_price=entry_price,
                quantity=quantity,
                exit_date=candles[exit_idx].date,
                exit_price=exit_price,
                exit_reason=exit_reason,
                days_held=exit_idx - entry_idx,
                net_pnl_krw=net,
                net_pnl_pct=net_pct,
            )
        )
        i = exit_idx + 1
    return trades


# ──────────────────────── 메인 ──────────────────────────


VARIANTS = [
    ("vpvr_val_reversal", "VPVR VAL Reversal (마루퐁)"),
    ("ma20_pullback", "MA20 눌림목+거래량 (주린맵)"),
    ("bb_lower_rsi", "BB하단+RSI<35 (이전 1위)"),
]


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
            volume=d.volume,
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
    }


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--universe", type=int, default=DEFAULT_UNIVERSE_SIZE)
    parser.add_argument("--start", default=None)
    parser.add_argument("--end", default=None)
    parser.add_argument("--out", default="/tmp/shadow_vpvr_result.json")
    parser.add_argument("--mode", default="mock", choices=["mock", "real"])
    args = parser.parse_args()

    end_date = args.end or datetime.now().strftime("%Y%m%d")
    start_date = args.start or (
        datetime.strptime(end_date, "%Y%m%d") - timedelta(days=DEFAULT_LOOKBACK_DAYS)
    ).strftime("%Y%m%d")
    print(
        f"분석 기간: {start_date} ~ {end_date} / universe={args.universe} / 자본 {CAPITAL_PER_TRADE:,}원"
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

    results = {name: VariantResult(name=name, label=label) for name, label in VARIANTS}
    failures: list[dict] = []

    for idx, item in enumerate(universe):
        code = item["code"]
        if idx > 0:
            await asyncio.sleep(0.3)
        try:
            candles = await fetch_candles(kis, code, start_date, end_date)
            if len(candles) < VPVR_LOOKBACK + 20:
                failures.append(
                    {"code": code, "reason": "insufficient", "count": len(candles)}
                )
                continue
            b = build_indicators(candles)
            for name, _ in VARIANTS:
                trades = simulate_variant(name, b, candles, code)
                results[name].trades.extend(trades)
            if (idx + 1) % 10 == 0:
                counts = " | ".join(
                    f"{n}={len(results[n].trades)}" for n, _ in VARIANTS
                )
                print(f"  진행 {idx + 1}/{len(universe)}  {counts}")
        except Exception as e:
            failures.append({"code": code, "reason": "error", "err": str(e)[:100]})

    print("\n" + "=" * 90)
    print(
        f"{'변형':<40} {'n':>5} {'승률':>7} {'누적순익':>14} {'ROI/거래':>10} {'평균보유':>9} {'Sharpe':>8}"
    )
    print("=" * 90)
    summaries = [variant_report(results[n]) for n, _ in VARIANTS]
    for s in summaries:
        if s.get("n", 0) == 0:
            print(f"{s['label']:<40} {'0':>5}")
            continue
        print(
            f"{s['label']:<40} {s['n']:>5} {s['win_rate']:>6.1f}% {s['net_total_krw']:>14,} "
            f"{s['roi_per_trade_pct']:>+9.3f}% {s['avg_days_held']:>8.1f}d {s['sharpe_like']:>8.3f}"
        )
    print("=" * 90)
    print()
    for s in summaries:
        if s.get("n", 0) == 0:
            continue
        print(f"  {s['label']}: exit={s['exit_breakdown']}")

    output = {
        "params": {
            "universe": args.universe,
            "start": start_date,
            "end": end_date,
            "capital_per_trade": CAPITAL_PER_TRADE,
            "round_trip_cost_pct": ROUND_TRIP_COST_PCT,
            "vpvr_lookback": VPVR_LOOKBACK,
            "vpvr_bins": VPVR_BINS,
            "vpvr_value_area_pct": VPVR_VALUE_AREA_PCT,
        },
        "summaries": summaries,
        "trades_by_variant": {
            n: [asdict(t) for t in results[n].trades] for n, _ in VARIANTS
        },
        "failures": failures,
    }
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    print(f"\n결과 저장: {args.out}  (failures={len(failures)})")
    await redis_client.aclose()


if __name__ == "__main__":
    asyncio.run(main())
