"""breakout 청산 horizon 정밀 검증 — T+1 분봉 리플레이 + T+2~T+5 일봉 꼬리.

일봉 cf(cf_closing_exit.py)의 근사 결함을 분봉으로 보완:
  ① T+1을 09:00부터 분 단위로 걸으며 SL -3% / 분할익절 +5%(50%)·+10%(전량) / 강제청산시각 /
     트레일링을 정확한 순서로 시뮬(일봉이 못하던 "SL 먼저냐 TP 먼저냐"·실제 10:00 가격).
  ② 베이스라인(현행 10:00)도 분봉으로 정밀 재현 — 일봉 cf의 "시가 프록시+당일고가 TP 과대" 제거.
  ③ T+2~T+5는 일봉 꼬리(멀티데이 SL+종가). 멀티데이 첫날(T+1)은 분봉 정밀.

두 모집단:
  [SYNTH] 라이브 진입룰 재스캔(최근 윈도우, API 한정) — 일봉 cf와 같은 신호의 분봉 재검증.
  [REAL]  실제 breakout 매수(trade) — 유니버스 자기선택 제거한 ground-truth 교차검증.

실행:
    docker cp counterfactual_daily.py auto-stock-api:/app/cfd.py
    docker cp cf_breakout_precise.py auto-stock-api:/app/cfbp.py
    docker exec -w /app auto-stock-api python cfbp.py --since 20260201 --max-synth 40

한계: ①분봉도 분 내부(고가·저가 동시터치)는 SL우선 보수. ②분할익절 잔여는 다음 레벨/SL/시간캡까지
라이드(엔진과 동일). ③비용 균일 0.33%(ETF 거래세면제 미반영=ETF엔 보수). ④멀티데이 T+2+는 일봉
근사(장중경로 무시). ⑤동일데이터 정책탐색=과적합, forward 전 운영 금지.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys

if "/app" not in sys.path:
    sys.path.insert(0, "/app")

from cfd import (  # noqa: E402
    CAPITAL_PER_TRADE,
    ROUND_TRIP_COST_PCT,
    entry_breakout,
    fetch_candles,
    load_live_config,
    load_universe,
)


def _r(px, e):
    return (px - e) / e if e > 0 else 0.0


def simulate(
    minutes_t1,
    daily_tail,
    entry,
    sl,
    levels,
    *,
    force_cutoff=None,
    trail=None,
    multiday_days=0,
):
    """청산 정책 1개를 T+1 분봉 + (옵션)일봉 꼬리에 시뮬. gross_pct 반환.

    minutes_t1: T+1 1분봉 리스트(시간 오름차순), 각 .time(HHMMSS)/.open/.high/.low/.close.
    daily_tail: [T+2, T+3, ...] DailyCandle(멀티데이용). multiday_days=보유 추가일수(0=T+1만).
    force_cutoff: "HHMMSS" 이상이면 잔여 시장가 청산(현행 10:00 등). None=T+1 종가까지 라이드.
    trail: peak 대비 되밀림 비율(0.03 등). None=비활성.
    levels: [(pct, sell_ratio), ...] 누적 분할익절, 마지막=잔여 전량.
    """
    remaining = 1.0
    realized = 0.0
    done = 0
    peak = entry

    def take_partials(r_high):
        nonlocal remaining, realized, done
        while done < len(levels) and r_high >= levels[done][0]:
            pct, ratio = levels[done]
            if done == len(levels) - 1:  # 마지막 레벨: 잔여 전량
                realized += remaining * pct
                remaining = 0.0
                done += 1
                return True
            realized += ratio * pct
            remaining -= ratio
            done += 1
        return remaining <= 1e-9

    # ── phase 1: T+1 분봉 ──────────────────────────────
    for m in minutes_t1:
        r_low, r_high, r_close = _r(m.low, entry), _r(m.high, entry), _r(m.close, entry)
        # SL (분 내부 저가 터치, 보수=SL 우선)
        if r_low <= sl:
            realized += remaining * sl
            return realized
        # 분할익절
        if take_partials(r_high):
            return realized
        # 트레일링 (이익 구간에서 peak 대비 되밀림)
        if trail is not None:
            peak = max(peak, m.high)
            if peak > entry and (peak - m.close) / peak >= trail:
                realized += remaining * r_close
                return realized
        # 시간 강제청산
        if force_cutoff is not None and m.time >= force_cutoff:
            realized += remaining * r_close
            return realized

    # T+1 분봉 소진 — 멀티데이 아니면 T+1 종가 청산
    if multiday_days <= 0:
        last_r = _r(minutes_t1[-1].close, entry) if minutes_t1 else 0.0
        realized += remaining * last_r
        return realized

    # ── phase 2: T+2~ 일봉 꼬리 ────────────────────────
    for d in daily_tail[:multiday_days]:
        r_open, r_low, r_high, r_close = (
            _r(d.open, entry),
            _r(d.low, entry),
            _r(d.high, entry),
            _r(d.close, entry),
        )
        if r_open <= sl:  # 갭 손절
            realized += remaining * r_open
            return realized
        if r_low <= sl:
            realized += remaining * sl
            return realized
        if take_partials(r_high):
            return realized
        if trail is not None:
            peak = max(peak, d.high)
            if peak > entry and (peak - d.close) / peak >= trail:
                realized += remaining * r_close
                return realized
    # 마지막 보유일 종가
    if daily_tail[:multiday_days]:
        realized += remaining * _r(daily_tail[multiday_days - 1].close, entry)
    return realized


POLICIES = [
    ("현행10:00", dict(force_cutoff="100000")),
    ("연장11:00", dict(force_cutoff="110000")),
    ("연장14:00", dict(force_cutoff="140000")),
    ("T1종가", dict()),  # 강제청산 없이 T+1 종가까지
    ("트레일3%_T1", dict(trail=0.03)),
    ("HOLD_T3", dict(multiday_days=2)),  # T+1..T+3
    ("HOLD_T5", dict(multiday_days=4)),  # T+1..T+5
    ("트레일3%_5d", dict(trail=0.03, multiday_days=4)),
]


def summarize(label, per_policy, cost):
    out = [f"\n===== {label} (진입 N={per_policy['__n__']}, 비용={cost}) ====="]
    out.append(
        f"{'정책':<14}{'승률%':>8}{'평균net%':>10}{'합계net원':>14}{'worst%':>9}  Δ합계(vs현행)"
    )
    base = None
    for name, _ in POLICIES:
        nets = per_policy[name]
        n = len(nets)
        if n == 0:
            out.append(f"{name:<14} (표본없음)")
            continue
        win = sum(1 for x in nets if x > 0) / n * 100
        avg = sum(nets) / n
        ssum = int(avg * CAPITAL_PER_TRADE * n)
        worst = min(nets) * 100
        if name == "현행10:00":
            base = ssum
        d = "" if base is None else f"{ssum - base:+,}"
        out.append(
            f"{name:<14}{win:>8.1f}{avg * 100:>10.3f}{ssum:>14,}{worst:>9.2f}  {d}"
        )
    return "\n".join(out)


async def _next_trading_day_minutes(kis, code, after_date, daily_dates):
    """after_date 다음 거래일의 분봉. daily_dates(해당종목 일봉 날짜 오름차순)에서 T+1 날짜 도출."""
    nxt = next((d for d in daily_dates if d > after_date), None)
    if not nxt:
        return None, None
    mins = await kis.get_minutes_by_date(code, nxt)
    return nxt, [m for m in mins if m.close_price > 0 and m.time]


async def run_population(label, entries, kis, sl, levels, cost, candles_by_code):
    """entries: list of (code, entry_date, entry_price, daily_candles_for_code)."""
    per_policy = {name: [] for name, _ in POLICIES}
    n_used = 0
    for code, edate, eprice, candles in entries:
        daily_dates = [c.date for c in candles]
        try:
            t1_date, mins = await _next_trading_day_minutes(
                kis, code, edate, daily_dates
            )
        except Exception as e:
            print(f"# 분봉 실패 {code} {edate}: {e}", file=sys.stderr)
            continue
        if not mins:
            continue
        # 일봉 꼬리 T+2..: t1_date 이후 일봉
        tail = [c for c in candles if c.date > t1_date]

        # MinutePrice → 통일 속성(open/high/low/close/time)
        class _M:
            __slots__ = ("time", "open", "high", "low", "close")

            def __init__(s, mp):
                s.time = mp.time
                s.open = mp.open_price
                s.high = mp.high_price
                s.low = mp.low_price
                s.close = mp.close_price

        mlist = [_M(mp) for mp in mins]
        n_used += 1
        for name, kw in POLICIES:
            g = simulate(mlist, tail, eprice, sl, levels, **kw)
            per_policy[name].append(g - cost)
    per_policy["__n__"] = n_used
    return summarize(label, per_policy, cost)


async def load_real_breakout_entries(kis, start, end):
    """실제 breakout 매수(real, filled/simulated/unconfirmed). LIFO 무시·진입 단위로 평가."""
    from sqlalchemy import text

    from app.common.database import async_session_factory

    rows = []
    async with async_session_factory() as db:
        res = await db.execute(
            text(
                "SELECT stock_code, price, to_char(created_at AT TIME ZONE 'Asia/Seoul','YYYYMMDD') d "
                "FROM trade WHERE strategy_type='breakout' AND side='buy' AND trading_mode='real' "
                "AND status IN ('filled','simulated','unconfirmed') ORDER BY created_at"
            )
        )
        for code, price, d in res.all():
            rows.append((code, d, float(price)))
    entries = []
    for code, d, price in rows:
        try:
            candles = await fetch_candles(kis, code, start, end)
        except Exception as e:
            print(f"# real 일봉 실패 {code}: {e}", file=sys.stderr)
            continue
        if candles:
            entries.append((code, d, int(price), candles))
    return entries


async def main():
    import logging
    from datetime import datetime, timedelta

    import app.bootstrap  # noqa: F401
    import structlog

    structlog.configure(
        wrapper_class=structlog.make_filtering_bound_logger(logging.WARNING)
    )

    from redis.asyncio import from_url

    from app.external.kis.auth import KisAuth
    from app.external.kis.domestic_stock import KisDomesticStock
    from app.external.kis.rest_client import KisRestClient

    p = argparse.ArgumentParser()
    p.add_argument(
        "--since",
        type=str,
        default=None,
        help="SYNTH 진입 최소일 YYYYMMDD(분봉 API 한정). 기본=최근 90일",
    )
    p.add_argument(
        "--max-synth", type=int, default=40, help="SYNTH 진입 상한(API 보호)"
    )
    p.add_argument("--universe", type=int, default=200)
    p.add_argument("--mode", choices=("mock", "real"), default="real")
    p.add_argument("--cost", type=float, default=ROUND_TRIP_COST_PCT)
    p.add_argument("--skip-real", action="store_true")
    p.add_argument("--skip-synth", action="store_true")
    args = p.parse_args()

    end = datetime.now().strftime("%Y%m%d")
    start = (datetime.now() - timedelta(days=730)).strftime("%Y%m%d")
    since = args.since or (datetime.now() - timedelta(days=90)).strftime("%Y%m%d")

    redis_client = from_url(
        os.getenv("REDIS_URL", "redis://auto-stock-redis:6379/0"), decode_responses=True
    )
    kis = KisDomesticStock(
        KisRestClient(KisAuth(redis_client=redis_client, mode=args.mode))
    )

    entry_cfg, exit_cfg = await load_live_config("breakout")
    sl, levels = exit_cfg["sl_pct"], exit_cfg["levels"]
    print(
        f"# breakout 정밀 cf  SL={sl} levels={levels} since={since} max_synth={args.max_synth} cost={args.cost}"
    )

    # ── REAL ground-truth ──
    if not args.skip_real:
        real_entries = await load_real_breakout_entries(kis, start, end)
        print(f"# [REAL] breakout 매수 진입 {len(real_entries)}건 (일봉 확보분)")
        print(
            await run_population(
                "[REAL] 실거래 breakout 진입",
                real_entries,
                kis,
                sl,
                levels,
                args.cost,
                {},
            )
        )

    # ── SYNTH 재스캔(최근 윈도우) ──
    if not args.skip_synth:
        universe = await load_universe(args.universe)
        synth_entries = []
        for item in universe:
            code = item["code"]
            try:
                candles = await fetch_candles(kis, code, start, end)
            except Exception:
                continue
            if len(candles) < 25:
                continue
            for i in range(20, len(candles) - 1):
                if candles[i].date < since:
                    continue
                ok, _ = entry_breakout(candles, i, entry_cfg)
                if not ok:
                    continue
                mrv = entry_cfg.get("max_realized_vol")
                if mrv is not None:
                    from cfd import realized_vol

                    if realized_vol(candles, i) > mrv:
                        continue
                if candles[i].close > 0:
                    synth_entries.append(
                        (code, candles[i].date, candles[i].close, candles)
                    )
        # 최근 진입 우선, 상한 적용(API 보호)
        synth_entries.sort(key=lambda e: e[1], reverse=True)
        synth_entries = synth_entries[: args.max_synth]
        print(
            f"# [SYNTH] 재스캔 진입 {len(synth_entries)}건 (since {since}, 상한 {args.max_synth})"
        )
        print(
            await run_population(
                "[SYNTH] 재스캔 breakout 진입",
                synth_entries,
                kis,
                sl,
                levels,
                args.cost,
                {},
            )
        )

    print(
        "\n# 한계: 분 내부 SL우선 보수·분할익절 잔여 라이드·비용균일0.33%(ETF보수)·"
        "멀티데이 T+2+ 일봉근사·동일데이터 정책탐색=과적합(forward 전 운영금지)."
    )


if __name__ == "__main__":
    asyncio.run(main())
