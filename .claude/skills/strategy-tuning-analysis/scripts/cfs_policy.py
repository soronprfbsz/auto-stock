"""scalping_vwap 청산 '정책' 반사실 비교 — 트레일링 제거/변경 검토 전용.

counterfactual_scalping_vwap.py 의 신호·tick 로드 로직을 재사용하되, simulate_exit 를
정책 파라미터(SL/timeout/trailing act·drop·floor/min_hold)로 일반화해 동일 진입 모집단에
여러 청산 정책을 재생하고 net pnl·승률·청산사유·평균 청산시각을 비교한다.

라이브 scalping_vwap 청산모델(strategy_config 실측 2026-06-24):
  SL=-2% / TP 비활성 / timeout 300s / no_momentum·be_plus 비활성 / min_hold_floor 30s
  trailing: activation=+1.5%, drop=-1.0%(peak대비), min_floor=+0.4%
  → 이 스크립트의 BASE(live) 정책과 동일.

핵심 산출:
  [P] 정책별 집계(베이스라인 진입군) — BASE vs no_trail vs 트레일링 변형들.
  [M] 페어드 매칭 — BASE 에서 trailing 으로 청산된 건만 골라 각 대안 정책에서의 실현손익과
      직접 비교(Δ). "트레일링으로 끝난 종목이 트레일링 없었으면 더 나았나"에 직접 답.

한계: counterfactual_scalping_vwap.py 와 동일(커버리지 부분적·min_sl_ticks 미반영·gross%·
      mock 제외·in-sample). 실행: docker exec -w /app auto-stock-api python cfsp.py
"""

import argparse
import asyncio
import bisect
import json as _json
import os
from datetime import datetime, timedelta, timezone

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

# 라이브 진입 베이스라인 (counterfactual_scalping_vwap.py 와 동일)
BASE_RANGE_MAX = 0.25
BASE_VWAPGAP_MAX = -0.005

# 라이브 청산 상수
SL_PCT = -0.02
TIMEOUT_SEC = 300
MIN_HOLD_SEC = 30.0  # config 미설정 → 기본 30s (trailing/timeout 게이트, SL은 즉발)

SIG_SQL = """
SELECT stock_code, created_at, price_at_event, context, phase, trading_mode
FROM scan_detail
WHERE strategy_type='scalping_vwap'
  AND phase IN ('signal','entry','signal_shadow')
  AND price_at_event IS NOT NULL AND price_at_event > 0
  AND context IS NOT NULL
  {days}{mode}
ORDER BY created_at;
"""

ALLTICKS_SQL = """
SELECT stock_code, recorded_at, price
FROM price_history
WHERE stock_code = ANY(:stocks) AND recorded_at BETWEEN :tmin AND :tmax AND price > 0
ORDER BY stock_code, recorded_at;
"""


def simulate_policy(entry_price, ticks, *, sl, timeout, act, drop, floor, min_hold):
    """tick 경로에 청산 정책 재생. act<=0 또는 drop<=0 이면 트레일링 비활성.
    라이브 check_exit 순서 모사: SL(즉발) → trailing(min_hold 후) → timeout."""
    if not ticks:
        return {"pnl_pct": 0.0, "exit_reason": "no_ticks", "exit_sec": 0}
    peak = 0.0
    last_pct, last_sec = 0.0, 0
    trail_on = act > 0 and drop > 0
    for sec, px in ticks:
        pnl = (px - entry_price) / entry_price
        last_pct, last_sec = pnl, sec
        if pnl > peak:
            peak = pnl
        # 1) SL — elapsed 무관 즉발
        if pnl <= sl:
            return {"pnl_pct": sl, "exit_reason": "stop_loss", "exit_sec": sec}
        # 2) trailing — min_hold 경과 후, peak>=act 이고 되밀림>=drop 이고 floor 이상
        if (
            trail_on
            and sec >= min_hold
            and peak >= act
            and (peak - pnl) >= drop
            and (floor <= 0.0 or pnl >= floor)
        ):
            return {"pnl_pct": pnl, "exit_reason": "trailing_stop", "exit_sec": sec}
        # 3) timeout
        if sec >= timeout:
            return {"pnl_pct": pnl, "exit_reason": "timeout", "exit_sec": sec}
    return {"pnl_pct": last_pct, "exit_reason": "timeout", "exit_sec": last_sec}


# 비교할 정책 목록 (label, dict)
POLICIES = [
    ("BASE(live)", dict(act=0.015, drop=0.010, floor=0.004)),
    ("no_trail", dict(act=0.0, drop=0.0, floor=0.0)),
    ("no_floor(pre-0616)", dict(act=0.015, drop=0.010, floor=0.0)),
    ("drop0.005", dict(act=0.015, drop=0.005, floor=0.004)),
    ("drop0.007", dict(act=0.015, drop=0.007, floor=0.004)),
    ("drop0.015", dict(act=0.015, drop=0.015, floor=0.004)),
    ("drop0.020", dict(act=0.015, drop=0.020, floor=0.004)),
    ("act0.010", dict(act=0.010, drop=0.010, floor=0.004)),
    ("act0.020", dict(act=0.020, drop=0.010, floor=0.004)),
    ("act0.025", dict(act=0.025, drop=0.010, floor=0.004)),
    ("act0.030", dict(act=0.030, drop=0.010, floor=0.004)),
    ("act0.010/drop0.005", dict(act=0.010, drop=0.005, floor=0.004)),
    ("act0.025/drop0.015", dict(act=0.025, drop=0.015, floor=0.004)),
]


def _run(entry, ticks, pol):
    return simulate_policy(
        entry,
        ticks,
        sl=SL_PCT,
        timeout=TIMEOUT_SEC,
        act=pol["act"],
        drop=pol["drop"],
        floor=pol["floor"],
        min_hold=MIN_HOLD_SEC,
    )


async def load_signals(db, days, mode):
    days_clause = (
        f"  AND created_at >= now() - interval '{int(days)} days'\n" if days else ""
    )
    mode_clause = f"  AND trading_mode = '{mode}'\n" if mode and mode != "all" else ""
    rows = (
        (await db.execute(text(SIG_SQL.format(days=days_clause, mode=mode_clause))))
        .mappings()
        .all()
    )
    sigs = []
    for r in rows:
        ctx = r["context"]
        if isinstance(ctx, str):
            try:
                ctx = _json.loads(ctx)
            except Exception:
                continue
        if not isinstance(ctx, dict):
            continue
        sigs.append(
            {
                "ctx": ctx,
                "entry": float(r["price_at_event"]),
                "t0": r["created_at"],
                "sc": r["stock_code"],
                "phase": r["phase"],
                "tm": r["trading_mode"],
            }
        )
    if not sigs:
        return []
    stocks = sorted({s["sc"] for s in sigs})
    tmin = min(s["t0"] for s in sigs)
    tmax = max(s["t0"] for s in sigs) + timedelta(seconds=TIMEOUT_SEC + 30)
    tick_rows = (
        await db.execute(
            text(ALLTICKS_SQL), {"stocks": stocks, "tmin": tmin, "tmax": tmax}
        )
    ).all()
    by_stock = {}
    for sc, ra, px in tick_rows:
        ts, ps = by_stock.setdefault(sc, ([], []))
        ts.append(ra)
        ps.append(float(px))
    out = []
    for s in sigs:
        ts, ps = by_stock.get(s["sc"], ([], []))
        if not ts:
            continue
        t0 = s["t0"]
        lo = bisect.bisect_left(ts, t0)
        hi = bisect.bisect_right(ts, t0 + timedelta(seconds=TIMEOUT_SEC + 30))
        ticks = [((ts[i] - t0).total_seconds(), ps[i]) for i in range(lo, hi)]
        if not ticks:
            continue
        out.append(
            {
                **s["ctx"],
                "ticks": ticks,
                "entry": s["entry"],
                "phase": s["phase"],
                "trading_mode": s["tm"],
                "stock_code": s["sc"],
                "t0": s["t0"],
            }
        )
    return out


def _agg(pnls):
    n = len(pnls)
    win = sum(1 for p in pnls if p > 0)
    return n, (win / n * 100 if n else 0.0), sum(pnls)


def report(signals, total):
    cov = len(signals) / total * 100 if total else 0.0
    print("# scalping_vwap 청산정책 반사실 비교 (트레일링 제거/변경 검토)")
    print(f"분석 시각: {datetime.now(timezone.utc).isoformat()}")
    print(f"라벨 모집단: {len(signals)}건 / 후보 {total}건 ({cov:.1f}% 커버리지)")
    real_n = sum(1 for s in signals if s.get("trading_mode") == "real")
    print(f"real={real_n} / mock={len(signals) - real_n}")

    base = [
        s
        for s in signals
        if s.get("range_position") is not None
        and s["range_position"] <= BASE_RANGE_MAX
        and s.get("vwap_day_gap") is not None
        and s["vwap_day_gap"] <= BASE_VWAPGAP_MAX
        and s.get("phase") != "signal_shadow"
    ]
    trig = [s for s in signals if s.get("phase") != "signal_shadow"]

    for label, pop in [
        (
            f"베이스라인 진입군 (range<={BASE_RANGE_MAX} AND vwap<={BASE_VWAPGAP_MAX}, signal+entry)",
            base,
        ),
        ("실트리거 전체 (signal+entry, 게이트 무관)", trig),
    ]:
        print(f"\n===== [P] 청산정책 비교 — {label} (n={len(pop)}) =====")
        print(
            f"  {'policy':<20} {'n':>4} {'win%':>6} {'pnl_sum%':>9} {'avg%':>7} {'avg_sec':>7}   exit_reason 분포"
        )
        for plabel, pol in POLICIES:
            res = [_run(s["entry"], s["ticks"], pol) for s in pop]
            pnls = [r["pnl_pct"] for r in res]
            n, wr, ps = _agg(pnls)
            avg = (ps / n * 100) if n else 0.0
            avg_sec = sum(r["exit_sec"] for r in res) / n if n else 0.0
            reasons = {}
            for r in res:
                reasons[r["exit_reason"]] = reasons.get(r["exit_reason"], 0) + 1
            rstr = " ".join(
                f"{k}={v}" for k, v in sorted(reasons.items(), key=lambda x: -x[1])
            )
            print(
                f"  {plabel:<20} {n:>4} {wr:>5.1f}% {ps * 100:>+8.3f}% {avg:>+6.3f}% {avg_sec:>6.0f}s   {rstr}"
            )
        print(
            "  해석: pnl_sum% = Σ(건별 gross 수익률). BASE보다 큰 정책이 그 모집단에서 우월(in-sample)."
        )

    # ── [M] 페어드 매칭: BASE 에서 trailing 청산된 건만 → 대안 정책 비교 ──
    print(
        "\n===== [M] BASE 에서 trailing_stop 으로 청산된 건의 대안 정책 실현손익 (페어드) ====="
    )
    print(
        "  '트레일링으로 끝난 종목이 트레일링이 없었거나 다른 파라미터였으면 얼마였나'에 직접 답."
    )
    for label, pop in [("베이스라인 진입군", base), ("실트리거 전체", trig)]:
        base_res = [
            (s, _run(s["entry"], s["ticks"], dict(act=0.015, drop=0.010, floor=0.004)))
            for s in pop
        ]
        trail_set = [(s, r) for s, r in base_res if r["exit_reason"] == "trailing_stop"]
        if not trail_set:
            print(f"\n  [{label}] BASE trailing 청산 0건 — 스킵")
            continue
        base_pnls = [r["pnl_pct"] for _s, r in trail_set]
        bn, bwr, bps = _agg(base_pnls)
        print(
            f"\n  [{label}] BASE trailing 청산 {bn}건: 승률 {bwr:.0f}%, pnl_sum={bps * 100:+.3f}%, avg={bps / bn * 100:+.3f}%"
        )
        print(
            f"  {'대안정책':<20} {'pnl_sum%':>9} {'Δ_vs_BASE%':>11} {'win%':>6}   대안 exit_reason 분포"
        )
        for plabel, pol in POLICIES:
            if plabel == "BASE(live)":
                continue
            alt = [_run(s["entry"], s["ticks"], pol) for s, _r in trail_set]
            alt_pnls = [r["pnl_pct"] for r in alt]
            n, wr, ps = _agg(alt_pnls)
            reasons = {}
            for r in alt:
                reasons[r["exit_reason"]] = reasons.get(r["exit_reason"], 0) + 1
            rstr = " ".join(
                f"{k}={v}" for k, v in sorted(reasons.items(), key=lambda x: -x[1])
            )
            print(
                f"  {plabel:<20} {ps * 100:>+8.3f}% {(ps - bps) * 100:>+10.3f}% {wr:>5.1f}%   {rstr}"
            )
        print(
            "  해석: Δ_vs_BASE 양수면 그 대안이 '트레일링 청산건'에서 더 나음. 음수면 BASE(트레일링)가 옳음."
        )

    print("\n===== [한계] =====")
    print(
        "  커버리지 부분적·min_sl_ticks 미반영·gross%(슬리피지·수수료 별도)·mock 제외·in-sample(forward 검증 전 운영 금지)."
    )


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["real", "mock", "all"], default="real")
    ap.add_argument("--days", type=int, default=None)
    args = ap.parse_args()
    url = os.getenv("DATABASE_URL")
    if not url:
        pw = os.environ.get("POSTGRES_PASSWORD", "")
        url = f"postgresql+asyncpg://soronprfbs1227:{pw}@postgres:5432/auto_stock"
    engine = create_async_engine(url)
    sm = async_sessionmaker(engine, expire_on_commit=False)
    async with sm() as db:
        mode_clause = f" AND trading_mode='{args.mode}'" if args.mode != "all" else ""
        days_clause = (
            f" AND created_at >= now() - interval '{int(args.days)} days'"
            if args.days
            else ""
        )
        total = (
            await db.execute(
                text(
                    "SELECT count(*) FROM scan_detail WHERE strategy_type='scalping_vwap' "
                    "AND phase IN ('signal','entry','signal_shadow')"
                    + mode_clause
                    + days_clause
                )
            )
        ).scalar_one()
        if args.mode != "real":
            print("  ⚠ mock 포함 — real 전용 권장.")
        signals = await load_signals(db, args.days, args.mode)
    await engine.dispose()
    report(signals, total)


if __name__ == "__main__":
    asyncio.run(main())
