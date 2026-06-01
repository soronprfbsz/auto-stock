"""scalping_vwap 청산룰 반사실(counterfactual) 시뮬레이터.

(구 counterfactual_scalping.py를 리네임·재작성. 구버전은 폐기된 레거시 `scalping`
strategy_type(2026-05-27/28 동결)과 그 신호별 EXIT_PARAMS/be_plus 모델을 타겟했는데,
라이브는 `scalping_vwap`이고 청산모델이 전혀 다르다 — 단순 forward 3-포인트로는 라이브의
트레일링·300s timeout을 못 모델링. counterfactual_daytrading.py와 동일하게 price_history
tick 경로를 리플레이한다.)

라이브 scalping_vwap 모델(strategy_config.config 실측, 2026-06-01):
  진입: entry_mode=range_and_vwap → range_position<=0.25(range_bottom_threshold) AND
        vwap_day_gap<=0.002(vwap_max_gap_pct). imbalance_ratio는 보조 확인신호(게이트 아님).
        그 외 게이트: 11:00 이전, min_exec_strength 80, min_change_pct 0.8 등.
  청산: 전 신호 SL=-2% / TP 비활성(9.99) / timeout 300s. be_plus·no_momentum 비활성.
        트레일링: activation=+1.5%, drop=-1.0%(peak 대비). → 사실상 SL/트레일링/타임아웃 단일모델.

auto-stock-api 컨테이너에서 실행 (app 모듈 + DB 접근):
    docker cp counterfactual_scalping_vwap.py auto-stock-api:/app/cfs.py
    docker exec -w /app auto-stock-api python cfs.py            # 기본 --mode real
옵션: --mode real|mock|all (기본 real) / --days N.

방법: scan_detail의 scalping_vwap signal/entry/signal_shadow 행에서 진입가(price_at_event)·
시각(created_at)·피처(context)를 끌어와, created_at~+300s의 price_history tick에 라이브 청산
모델(SL/trailing/timeout)을 재생해 가상 실현손익률을 라벨링한다. 베이스라인은 현행 진입
임계값(range_position<=0.25 AND vwap_day_gap<=0.002), 스윕은 두 핵심 피처를 변화시켜 본다.

한계(출력 풋노트):
  ① 라벨 커버리지 부분적 — price_at_event + created_at~+300s 구간 price_history tick 존재 행만.
  ② min_sl_ticks(3) 미반영 — 저가주(<~5천원)에서 effective SL이 -2%보다 넓어질 수 있으나
     min_price=3000이라 영향 작음. 절대 P&L은 근사, 임계값 간 상대비교가 유효.
  ③ 진입가=price_at_event(신호 스냅샷) ≈ 실제 체결가. 슬리피지·수수료 미반영(gross%).
  ④ mock은 유령체결로 시세와 괴리 → real 전용. ⑤ 동일 데이터 임계값 탐색=과적합, forward 검증 전 운영 금지.
"""

import argparse
import asyncio
import json as _json
import os
from datetime import datetime, timedelta, timezone

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

# 라이브 scalping_vwap 청산 파라미터 (strategy_config 실측)
SL_PCT = -0.02
TIMEOUT_SEC = 300
TRAIL_ACT_PCT = 0.015
TRAIL_DROP_PCT = 0.010

# 현행 진입 베이스라인
BASE_RANGE_MAX = 0.25  # range_position <= 0.25
BASE_VWAPGAP_MAX = 0.002  # vwap_day_gap <= 0.002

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

# price_history엔 (stock_code, recorded_at) 인덱스가 없어(PK만) 신호별 쿼리는 매번 풀스캔 →
# 신호 N건이면 N회 풀스캔으로 비실용적. 필요한 종목·기간을 단 1회 스캔으로 받아 메모리에서 슬라이스한다.
ALLTICKS_SQL = """
SELECT stock_code, recorded_at, price
FROM price_history
WHERE stock_code = ANY(:stocks) AND recorded_at BETWEEN :tmin AND :tmax AND price > 0
ORDER BY stock_code, recorded_at;
"""


def simulate_exit(entry_price: float, ticks: list[tuple[float, float]]) -> dict:
    """라이브 scalping_vwap 청산모델(SL -2% / trailing +1.5%→-1.0% / 300s)을 tick 경로에 재생.
    ticks: [(sec_offset, price)] 진입~+300s. 트리거 없으면 마지막 tick에서 timeout."""
    if not ticks:
        return {"pnl_pct": 0.0, "exit_reason": "no_ticks", "exit_sec": 0}
    peak = 0.0
    last_pct, last_sec = 0.0, 0
    for sec, px in ticks:
        pnl = (px - entry_price) / entry_price
        last_pct, last_sec = pnl, sec
        if pnl > peak:
            peak = pnl
        if pnl <= SL_PCT:
            return {"pnl_pct": SL_PCT, "exit_reason": "stop_loss", "exit_sec": sec}
        if peak >= TRAIL_ACT_PCT and (peak - pnl) >= TRAIL_DROP_PCT:
            return {"pnl_pct": pnl, "exit_reason": "trailing_stop", "exit_sec": sec}
        if sec >= TIMEOUT_SEC:
            return {"pnl_pct": pnl, "exit_reason": "timeout", "exit_sec": sec}
    return {"pnl_pct": last_pct, "exit_reason": "timeout", "exit_sec": last_sec}


async def load_signals(db, days, mode):
    import bisect

    days_clause = (
        f"  AND created_at >= now() - interval '{int(days)} days'\n" if days else ""
    )
    mode_clause = f"  AND trading_mode = '{mode}'\n" if mode and mode != "all" else ""
    rows = (
        (await db.execute(text(SIG_SQL.format(days=days_clause, mode=mode_clause))))
        .mappings()
        .all()
    )
    # 1) 신호 파싱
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

    # 2) 필요한 종목·기간 tick을 단 1회 스캔으로 (인덱스 부재 풀스캔 1회)
    stocks = sorted({s["sc"] for s in sigs})
    tmin = min(s["t0"] for s in sigs)
    tmax = max(s["t0"] for s in sigs) + timedelta(seconds=TIMEOUT_SEC + 30)
    tick_rows = (
        await db.execute(
            text(ALLTICKS_SQL), {"stocks": stocks, "tmin": tmin, "tmax": tmax}
        )
    ).all()
    by_stock: dict[str, tuple[list, list]] = {}
    for sc, ra, px in tick_rows:
        ts, ps = by_stock.setdefault(sc, ([], []))
        ts.append(ra)
        ps.append(float(px))

    # 3) 신호별 [t0, t0+300s] 슬라이스 → 청산 시뮬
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
        info = simulate_exit(s["entry"], ticks)
        out.append(
            {
                **s["ctx"],
                "pnl_pct": info["pnl_pct"],
                "exit_reason": info["exit_reason"],
                "phase": s["phase"],
                "trading_mode": s["tm"],
                "stock_code": s["sc"],
            }
        )
    return out


def _agg(rows):
    n = len(rows)
    win = sum(1 for s in rows if s["pnl_pct"] > 0)
    return n, (win / n * 100 if n else 0.0), sum(s["pnl_pct"] for s in rows)


def _sweep_le(signals, feat, candidates):
    """feat <= threshold 필터(낮을수록 좋은 피처: range_position, vwap_day_gap)."""
    out = []
    for th in candidates:
        kept = [s for s in signals if s.get(feat) is not None and s[feat] <= th]
        n, wr, ps = _agg(kept)
        out.append((th, n, wr, ps))
    return out


def report(signals, total):
    cov = len(signals) / total * 100 if total else 0.0
    print(
        "# scalping_vwap 반사실 분석 (tick 경로 리플레이: SL -2% / trailing +1.5%→-1.0% / 300s)"
    )
    print(f"분석 시각: {datetime.now(timezone.utc).isoformat()}")
    print(f"라벨 모집단: {len(signals)}건 / 후보 {total}건 ({cov:.1f}% 커버리지)")
    mock_n = sum(1 for s in signals if s.get("trading_mode") == "mock")
    real_n = sum(1 for s in signals if s.get("trading_mode") == "real")
    print(f"mock={mock_n} / real={real_n}")
    if not signals:
        print("라벨 가능한 신호 없음.")
        return

    shadow = sum(1 for s in signals if s.get("phase") == "signal_shadow")
    print(
        f"phase: signal_shadow={shadow}(near-miss 루즈닝 분석용) / signal+entry={len(signals) - shadow}\n"
    )

    print(
        f"===== [1] 베이스라인 (현행 live: range_position<={BASE_RANGE_MAX} AND vwap_day_gap<={BASE_VWAPGAP_MAX}) ====="
    )
    base = [
        s
        for s in signals
        if s.get("range_position") is not None
        and s["range_position"] <= BASE_RANGE_MAX
        and s.get("vwap_day_gap") is not None
        and s["vwap_day_gap"] <= BASE_VWAPGAP_MAX
    ]
    n, wr, ps = _agg(base)
    print(f"  건수={n}, 승률={wr:.1f}%, pnl_sum={ps:+.4f}")
    reasons = {}
    for s in base:
        reasons[s.get("exit_reason", "?")] = (
            reasons.get(s.get("exit_reason", "?"), 0) + 1
        )
    print(f"  청산사유: {reasons}\n")

    print(
        "===== [2] 진입 임계값 스윕 (낮을수록 좋은 피처 → feature<=threshold, 최소 10건) ====="
    )
    for feat, lab in [
        ("range_position", "range_position(<=0.25 현행)"),
        ("vwap_day_gap", "vwap_day_gap(<=0.002 현행)"),
    ]:
        vals = sorted(s[feat] for s in signals if s.get(feat) is not None)
        if not vals:
            print(f"\n  [{lab}] 값 없음 — 스킵")
            continue
        cands = sorted(
            {
                round(vals[min(len(vals) - 1, int(len(vals) * p / 100))], 4)
                for p in (10, 25, 50, 75, 90)
            }
        )
        rows = _sweep_le(signals, feat, cands)
        elig = [r for r in rows if r[1] >= 10]
        best = max(elig, key=lambda r: r[3])[0] if elig else None
        print(f"\n  [{lab}] 관찰 {min(vals):.4g}~{max(vals):.4g} (n={len(vals)})")
        print(f"  {'threshold<=':>12} {'kept':>5} {'win%':>7} {'pnl_sum':>10}")
        for th, k, wr_, ps_ in rows:
            print(
                f"  {th:>12.4f} {k:>5} {wr_:>6.1f}% {ps_:>+10.4f}{' ★' if th == best else ''}"
            )

    print("\n===== [3] 페어 그리드: range_position × vwap_day_gap =====")
    rcols = [("<=0.10", 0.10), ("<=0.25", 0.25), ("<=0.40", 0.40), ("all", 9.9)]
    vrows = [("<=0.001", 0.001), ("<=0.002", 0.002), ("<=0.005", 0.005), ("all", 9.9)]
    hdr = f"{'rng\\vwapgap':<14}" + "".join(f"{v[0]:>18}" for v in vrows)
    print(hdr)
    print("-" * len(hdr))
    for rl, rmax in rcols:
        parts = [f"{rl:<14}"]
        for vl, vmax in vrows:
            cell = [
                s
                for s in signals
                if s.get("range_position") is not None
                and s["range_position"] <= rmax
                and s.get("vwap_day_gap") is not None
                and s["vwap_day_gap"] <= vmax
            ]
            if not cell:
                parts.append(f"{'—':>18}")
            else:
                n_, wr_, ps_ = _agg(cell)
                parts.append(f"n={n_} {wr_:.0f}% {ps_:+.3f}".rjust(18))
        print("".join(parts))

    print("\n===== [한계] =====")
    print(
        "  ① 커버리지: price_at_event + created_at~+300s price_history tick 존재 행만 라벨."
    )
    print(
        "  ② min_sl_ticks(3) 미반영(저가주 SL 근사). gross%(슬리피지·수수료 별도). ③ mock 제외 권장."
    )
    print("  ④ 동일 데이터 임계값 탐색=과적합 — forward 검증 전 운영 금지.")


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
            print(
                "  ⚠ mock 포함 — 유령체결로 체결가가 시세와 불일치, 리플레이 신뢰 불가(real 전용)."
            )
        signals = await load_signals(db, args.days, args.mode)
    await engine.dispose()
    report(signals, total)


if __name__ == "__main__":
    asyncio.run(main())
