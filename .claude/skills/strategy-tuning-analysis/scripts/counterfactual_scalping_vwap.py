"""scalping_vwap 청산룰 반사실(counterfactual) 시뮬레이터.

(구 counterfactual_scalping.py를 리네임·재작성. 구버전은 폐기된 레거시 `scalping`
strategy_type(2026-05-27/28 동결)과 그 신호별 EXIT_PARAMS/be_plus 모델을 타겟했는데,
라이브는 `scalping_vwap`이고 청산모델이 전혀 다르다 — 단순 forward 3-포인트로는 라이브의
트레일링·300s timeout을 못 모델링. counterfactual_daytrading.py와 동일하게 price_history
tick 경로를 리플레이한다.)

라이브 scalping_vwap 모델(strategy_config.config 실측, 2026-06-08 재확인):
  진입: entry_mode=range_and_vwap → range_position<=0.25(range_bottom_threshold) AND
        vwap_day_gap<=-0.005(vwap_max_gap_pct, 06-04 적용·06-05부터 enforce). imbalance_ratio는 보조.
        그 외 게이트: 11:00 이전, min_exec_strength 80, min_change_pct 0.8 등.
  청산: 전 신호 SL=-2% / TP 비활성(9.99) / timeout 300s. be_plus·no_momentum 비활성.
        트레일링: activation=+1.5%, drop=-1.0%(peak 대비), 손익분기 하한 +0.4%(min_floor, 06-16).
        → 사실상 SL/트레일링/타임아웃 단일모델. (청산 '정책' 비교는 sibling cfs_policy.py)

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
# trailing 손익분기 하한(2026-06-16 추가, 라이브 0.004): 되밀린 현재가 pnl 이 이 값
# 미만이면 trailing 청산을 건너뛴다(1틱 오버슈트로 수수료 손해 확정 방지, SL/timeout 위임).
TRAIL_FLOOR_PCT = 0.004

# 현행 진입 베이스라인
BASE_RANGE_MAX = 0.25  # range_position <= 0.25
BASE_VWAPGAP_MAX = -0.005  # vwap_day_gap <= -0.005 (라이브 실측, 06-05부터 enforce)

# 바운스 확인(반등 후 진입) 실험 파라미터
BOUNCE_CONFIRM_WINDOW_SEC = (
    120  # 신호 후 이 시간 내에 반등을 못 찾으면 진입 스킵(=계속 하락하는 칼날)
)
BOUNCE_PCTS = (0.001, 0.002, 0.003, 0.005, 0.007, 0.010)  # running_min 대비 회복폭 후보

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
    """라이브 scalping_vwap 청산모델(SL -2% / trailing +1.5%→-1.0%, 손익분기 하한 +0.4% / 300s)을
    tick 경로에 재생. ticks: [(sec_offset, price)] 진입~+300s. 트리거 없으면 마지막 tick에서 timeout."""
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
        # trailing: peak>=act 이고 되밀림>=drop 이고 되밀린 pnl 이 손익분기 하한(floor) 이상일 때만.
        # floor 미만이면 SL/timeout 에 위임(라이브 trailing_stop_min_floor_pct=0.004 정합).
        if (
            peak >= TRAIL_ACT_PCT
            and (peak - pnl) >= TRAIL_DROP_PCT
            and (TRAIL_FLOOR_PCT <= 0.0 or pnl >= TRAIL_FLOOR_PCT)
        ):
            return {"pnl_pct": pnl, "exit_reason": "trailing_stop", "exit_sec": sec}
        if sec >= TIMEOUT_SEC:
            return {"pnl_pct": pnl, "exit_reason": "timeout", "exit_sec": sec}
    return {"pnl_pct": last_pct, "exit_reason": "timeout", "exit_sec": last_sec}


def simulate_bounce_entry(
    orig_entry: float, ticks: list[tuple[float, float]], bounce_pct: float
) -> dict | None:
    """반등 후 진입 모델: 신호 시점(t0) 즉시 진입하지 않고, running_min(직전 저점) 대비
    +bounce_pct 회복을 처음 확인한 tick 에서 진입한다. 진입 후 [t1, t1+300s] 경로에 청산모델 재생.

    running_min 은 orig_entry 에서 시작 → 가격이 먼저 빠지면 더 낮은 곳에서 진입(칼날 회피),
    먼저 오르면 orig_entry×(1+bounce) 부근에서 진입(약간 늦지만 모멘텀 확인).
    BOUNCE_CONFIRM_WINDOW_SEC 안에 반등을 못 찾으면(계속 하락) None → 진입 스킵."""
    running_min = orig_entry
    entry_idx = None
    for i, (sec, px) in enumerate(ticks):
        if sec > BOUNCE_CONFIRM_WINDOW_SEC:
            break
        if px < running_min:
            running_min = px
        if px >= running_min * (1 + bounce_pct):
            entry_idx = i
            break
    if entry_idx is None:
        return None
    t1_sec, p1 = ticks[entry_idx]
    # 진입 후 경로를 t1 기준 sec_offset 으로 재정렬해 청산모델 재생
    fwd = [(s - t1_sec, px) for s, px in ticks[entry_idx:]]
    info = simulate_exit(p1, fwd)
    return {
        "pnl_pct": info["pnl_pct"],
        "exit_reason": info["exit_reason"],
        "entry_price": p1,
        "entry_sec": t1_sec,
        "entry_improve_pct": (orig_entry - p1) / orig_entry,  # +면 더 싸게 삼
    }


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
    tmax = max(s["t0"] for s in sigs) + timedelta(
        seconds=BOUNCE_CONFIRM_WINDOW_SEC + TIMEOUT_SEC + 30
    )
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
        hi = bisect.bisect_right(
            ts,
            t0 + timedelta(seconds=BOUNCE_CONFIRM_WINDOW_SEC + TIMEOUT_SEC + 30),
        )
        ticks = [((ts[i] - t0).total_seconds(), ps[i]) for i in range(lo, hi)]
        if not ticks:
            continue
        info = simulate_exit(s["entry"], ticks)
        out.append(
            {
                **s["ctx"],
                "pnl_pct": info["pnl_pct"],
                "exit_reason": info["exit_reason"],
                "ticks": ticks,
                "entry": s["entry"],
                "phase": s["phase"],
                "trading_mode": s["tm"],
                "stock_code": s["sc"],
                "t0": s["t0"],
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

    print(
        "\n===== [4] falling-knife 게이트 검증: 베이스라인에 recent_60s_pct>=threshold 추가 ====="
    )
    print("  recent_60s_pct=진입 직전 60초 변화율. 음수↓=급락 중 진입(떨어지는 칼날).")
    print(
        "  block if<th → th 미만(더 급락)인 진입을 차단. dropped=차단된 진입의 실현손익."
    )
    # 실제 트리거(signal/entry)만 — shadow(near-miss 거부)는 현행 진입군이 아님
    base_real = [s for s in base if s.get("phase") != "signal_shadow"]
    feat = "recent_60s_pct"
    bvals = sorted(s[feat] for s in base_real if s.get(feat) is not None)
    n_none = sum(1 for s in base_real if s.get(feat) is None)
    print(
        f"  베이스라인(signal+entry) {len(base_real)}건 중 {feat} 보유 {len(bvals)}건 (없음 {n_none})"
    )
    if not bvals:
        print("  recent_60s_pct 값 없음 — 스킵")
    else:
        print(f"  관찰 범위 {min(bvals):.3f}~{max(bvals):.3f}")
        cands = [-2.0, -1.5, -1.0, -0.7, -0.5, -0.3, -0.2, 0.0]
        print(
            f"  {'block if<':>9} | {'kept_n':>6} {'kept_win%':>9} {'kept_pnl':>9} | {'drop_n':>6} {'drop_win%':>9} {'drop_pnl':>9}"
        )
        for th in cands:
            kept = [s for s in base_real if s.get(feat) is None or s[feat] >= th]
            dropped = [s for s in base_real if s.get(feat) is not None and s[feat] < th]
            kn, kwr, kps = _agg(kept)
            dn, dwr, dps = _agg(dropped)
            print(
                f"  {th:>9.2f} | {kn:>6} {kwr:>8.1f}% {kps:>+9.4f} | {dn:>6} {dwr:>8.1f}% {dps:>+9.4f}"
            )
        print(
            "  해석: drop_pnl 음수 & drop_win 낮음 → 그 임계값 차단이 손실 회피(게이트 정당)."
        )
        print(
            "        drop_pnl 양수 → 승자를 죽임(차단 금지). kept_pnl이 베이스라인보다 개선되는 th가 최적."
        )

    print(
        f"\n===== [5] 바운스 확인 진입 검증: 즉시진입 vs 저점+b% 반등 후 진입 (window={BOUNCE_CONFIRM_WINDOW_SEC}s) ====="
    )
    print(
        "  신호 시점 즉시 진입(BASE) 대신, running_min 대비 +b% 회복을 확인한 tick에서 진입."
    )
    print(
        "  반등을 window 내에 못 찾으면 진입 스킵(계속 하락=칼날 회피). improve%=원진입가 대비 더 싸게 산 비율."
    )

    def _bounce_report(pop, label):
        if not pop:
            print(f"\n  [{label}] 표본 없음")
            return
        bn, bwr, bps = _agg(pop)
        print(f"\n  [{label}] n={len(pop)}")
        print(
            f"  {'mode':>14} {'entered':>7} {'skip':>5} {'win%':>6} {'pnl_sum':>9} {'avg_improve%':>12} {'avg_delay_s':>11}"
        )
        print(
            f"  {'BASE(즉시)':>14} {bn:>7} {0:>5} {bwr:>5.1f}% {bps:>+9.4f} {0.0:>11.3f}% {0.0:>10.1f}s"
        )
        for b in BOUNCE_PCTS:
            entered = []
            improves = []
            delays = []
            for s in pop:
                res = simulate_bounce_entry(s["entry"], s.get("ticks", []), b)
                if res is None:
                    continue
                entered.append({"pnl_pct": res["pnl_pct"]})
                improves.append(res["entry_improve_pct"])
                delays.append(res["entry_sec"])
            en, ewr, eps = _agg(entered)
            skip = len(pop) - en
            ai = sum(improves) / len(improves) * 100 if improves else 0.0
            ad = sum(delays) / len(delays) if delays else 0.0
            print(
                f"  {('bounce +' + format(b * 100, '.1f') + '%'):>14} {en:>7} {skip:>5} {ewr:>5.1f}% {eps:>+9.4f} {ai:>+11.3f}% {ad:>10.1f}s"
            )

    _bounce_report(base_real, "전체 진입(signal+entry)")
    steep = [
        s
        for s in base_real
        if s.get("recent_60s_pct") is not None and s["recent_60s_pct"] < -0.5
    ]
    _bounce_report(steep, "급락 중 진입 subset (recent_60s_pct<-0.5%)")
    print(
        "\n  해석: bounce 행의 pnl_sum이 BASE보다 크고 entered가 충분히 유지되면 매수시점 변경이 유효."
    )
    print(
        "        skip↑은 칼날 회피(좋음)일 수도, 승자 누락(나쁨)일 수도 — pnl_sum로 종합 판단."
    )

    print(
        "\n===== [6] vwap_max_gap 조이기 × falling-knife 차단 조합 (range_position<=0.25 고정) ====="
    )
    print(
        "  현행 vwap_max_gap=+0.002(VWAP +0.2%까지 허용). 음수로 조이면 VWAP 아래에서만 진입."
    )
    print("  셀 = n / win% / pnl_sum. signal+entry(실트리거)만, shadow 제외.")
    pop = [
        s
        for s in signals
        if s.get("phase") != "signal_shadow"
        and s.get("range_position") is not None
        and s["range_position"] <= BASE_RANGE_MAX
    ]

    def _cell(rows):
        if not rows:
            return f"{'—':>20}"
        n_, wr_, ps_ = _agg(rows)
        return f"n={n_} {wr_:.0f}% {ps_:+.3f}".rjust(20)

    knife_cols = [
        ("knife:off", None),
        ("60s>=-1.0%", -1.0),
        ("60s>=-0.5%", -0.5),
    ]
    vrows = [
        ("vwap<=+0.002(현)", 0.002),
        ("vwap<=0.000", 0.000),
        ("vwap<=-0.002", -0.002),
        ("vwap<=-0.005", -0.005),
        ("vwap<=-0.008", -0.008),
    ]
    hdr = f"{'':<18}" + "".join(f"{c[0]:>20}" for c in knife_cols)
    print(hdr)
    print("-" * len(hdr))
    for vl, vmax in vrows:
        parts = [f"{vl:<18}"]
        for _cl, kmin in knife_cols:
            cell = [
                s
                for s in pop
                if s.get("vwap_day_gap") is not None
                and s["vwap_day_gap"] <= vmax
                and (
                    kmin is None
                    or (
                        s.get("recent_60s_pct") is not None
                        and s["recent_60s_pct"] >= kmin
                    )
                )
            ]
            parts.append(_cell(cell))
        print("".join(parts))
    print(
        "  해석: 좌상단(현행)에서 우/하로 갈수록 진입 조건 강화. pnl_sum이 +로 도는 셀이 목표."
    )
    print("        단 n이 급감하면 진입기회 희생 — n과 pnl_sum 균형으로 판단.")

    print(
        "\n===== [7] 진입 시각 컷오프 스윕 (KST 진입 틱 시각, 현행 컷오프 11:00) ====="
    )
    print(
        "  '10시대 손실 집중' 관찰의 cf 검증. kept=컷오프 이전 진입 유지, drop=컷오프 이후 진입 차단분."
    )
    kst = timezone(timedelta(hours=9))

    def _mins(s):
        t = s["t0"].astimezone(kst)
        return t.hour * 60 + t.minute

    pops7 = [
        (
            "실트리거 전체(signal+entry, 게이트 무관)",
            [s for s in signals if s.get("phase") != "signal_shadow"],
        ),
        ("현행 게이트 적용(signal+entry)", base_real),
        ("현행 게이트 적용(shadow 포함)", base),
    ]
    buckets7 = [
        ("~09:30", 0, 570),
        ("09:30~09:50", 570, 590),
        ("09:50~10:00", 590, 600),
        ("10:00~10:30", 600, 630),
        ("10:30~11:00", 630, 660),
        ("11:00~", 660, 100000),
    ]
    cutoffs7 = [("09:50", 590), ("10:00", 600), ("10:30", 630), ("11:00(현행)", 660)]
    for label7, pop7 in pops7:
        pop_t = [s for s in pop7 if s.get("t0") is not None]
        miss_t = len(pop7) - len(pop_t)
        print(
            f"\n  [{label7}] n={len(pop_t)}"
            + (f" (t0 결측 {miss_t} 제외)" if miss_t else "")
        )
        print(f"  {'bucket':>12} {'n':>5} {'win%':>7} {'pnl_sum':>10}")
        for bl, lo_m, hi_m in buckets7:
            rows_b = [s for s in pop_t if lo_m <= _mins(s) < hi_m]
            n_, wr_, ps_ = _agg(rows_b)
            print(f"  {bl:>12} {n_:>5} {wr_:>6.1f}% {ps_:>+10.4f}")
        print(
            f"  {'cutoff<':>12} | {'kept_n':>6} {'kept_win%':>9} {'kept_pnl':>9} | {'drop_n':>6} {'drop_win%':>9} {'drop_pnl':>9}"
        )
        for cl, cm in cutoffs7:
            kept = [s for s in pop_t if _mins(s) < cm]
            dropped = [s for s in pop_t if _mins(s) >= cm]
            kn, kwr, kps = _agg(kept)
            dn, dwr, dps = _agg(dropped)
            print(
                f"  {cl:>12} | {kn:>6} {kwr:>8.1f}% {kps:>+9.4f} | {dn:>6} {dwr:>8.1f}% {dps:>+9.4f}"
            )
    print(
        "  해석: drop_pnl 음수·drop_win 낮음 → 그 컷오프 단축이 손실 회피. drop_pnl 양수 → 승자 희생(단축 금지)."
    )

    print(
        "\n===== [8] 페어그리드 확장: vwap_day_gap 행(현행 -0.005 포함) × range_position 열(0.25 현행/0.40/제거) ====="
    )
    print(
        "  기존 [3] 그리드에 현행 vwap 행(-0.005)이 없어 range 완화 판단이 막혀 있던 도구 갭을 메움."
    )
    vrows8 = [
        ("vwap<=-0.008", -0.008),
        ("vwap<=-0.005(현)", -0.005),
        ("vwap<=-0.002", -0.002),
        ("vwap<=0.000", 0.000),
        ("vwap<=+0.002", 0.002),
    ]
    rcols8 = [
        ("rng<=0.10", 0.10),
        ("rng<=0.25(현)", 0.25),
        ("rng<=0.40", 0.40),
        ("rng제거", None),
    ]
    pops8 = [
        (
            "실트리거(signal+entry)",
            [s for s in signals if s.get("phase") != "signal_shadow"],
        ),
        ("shadow 포함 전체", signals),
    ]
    for label8, pop8 in pops8:
        print(
            f"\n  [{label8}] n={len(pop8)}  (셀=n/win%/pnl_sum, rng제거=range_position 무필터·결측 포함)"
        )
        hdr8 = f"  {'':<18}" + "".join(f"{c[0]:>20}" for c in rcols8)
        print(hdr8)
        print("  " + "-" * (len(hdr8) - 2))
        for vl, vmax in vrows8:
            parts = [f"  {vl:<18}"]
            for _rl, rmax in rcols8:
                cell = [
                    s
                    for s in pop8
                    if s.get("vwap_day_gap") is not None
                    and s["vwap_day_gap"] <= vmax
                    and (
                        rmax is None
                        or (
                            s.get("range_position") is not None
                            and s["range_position"] <= rmax
                        )
                    )
                ]
                parts.append(_cell(cell))
            print("".join(parts))
        # 증분 분해: 현행 vwap<=-0.005 고정 시 range 완화가 '새로' 들여보내는 모집단만 따로 본다
        cur8 = [
            s
            for s in pop8
            if s.get("vwap_day_gap") is not None
            and s["vwap_day_gap"] <= BASE_VWAPGAP_MAX
        ]
        inc1 = [
            s
            for s in cur8
            if s.get("range_position") is not None
            and 0.25 < s["range_position"] <= 0.40
        ]
        inc2 = [
            s
            for s in cur8
            if s.get("range_position") is None or s["range_position"] > 0.40
        ]
        for il, ip in [
            ("증분 0.25<rng<=0.40", inc1),
            ("증분 rng>0.40(또는 결측)", inc2),
        ]:
            n_, wr_, ps_ = _agg(ip)
            rs_ = {}
            for s in ip:
                rs_[s.get("exit_reason", "?")] = (
                    rs_.get(s.get("exit_reason", "?"), 0) + 1
                )
            print(
                f"  vwap<=-0.005 {il}: n={n_} win={wr_:.1f}% pnl_sum={ps_:+.4f} 청산={rs_}"
            )
    print(
        "  해석: 증분 pnl_sum 양수면 range 완화가 이득, 음수면 현행 유지. 셀 비교는 누적이라 증분 행이 결정적."
    )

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
