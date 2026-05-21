"""스캘핑 청산룰 반사실적(counterfactual) 시뮬레이터.

실제 틱 청산룰(tick_exit_rules.py)을 +60/+120/+180s 전진 가격 스냅샷에 재생하여
각 신호의 가상 실현 손익률과 청산 사유를 라벨링한다.
임계값 스윕 분석에서 사용할 핵심 라벨 함수.

auto-stock-api 컨테이너 안에서 실행한다 (app 모듈 + DB 접근 필요):
    docker cp counterfactual_scalping.py auto-stock-api:/app/
    docker exec -w /app auto-stock-api python counterfactual_scalping.py

옵션:
    --days N        최근 N일 scan_detail 행만 (기본: 전체)
    --mode mock|real  mock/real 모드 필터 (기본: 전체)

한계 사항:
    - 라벨 커버리지 ~27% (price_at_event + forward price 존재 행만)
    - 3-포인트 intrabar 근사 (60/120/180s): 실제 틱 청산과 오차 있음
    - primary_signal 추론: 실제 발화 신호 타입이 DB에 기록되지 않아 context 피처로 추론.
      (range_position<=0.4 → range_bottom_entry, imbalance_ratio>=1.3 → orderbook_imbalance)
      이 추론은 청산룰 파라미터 선택에만 영향 — P&L 절대값에 오차 발생 가능.
    - signal_shadow 행: 루즈닝 분석용이나 엔진 변경 배포 전까지 0건 (데이터 축적 대기).
"""

EXIT_PARAMS = {
    "orderbook_imbalance": (210, 0.012, -0.006),
    "range_bottom_entry": (270, 0.018, -0.009),
    "strength_surge": (180, 0.012, -0.006),
    "tick_impulse": (240, 0.012, -0.006),
    "volume_spike": (270, 0.020, -0.010),
}
_DEFAULT = (180, 0.012, -0.006)
BE_PLUS_SEC = 90.0
BE_PLUS_PCT = 0.008


def simulate_exit_pnl(
    primary_signal: str, entry_price: float, fwd: dict[int, float | None]
) -> dict:
    """forward path에 청산룰 재생 → {pnl_pct, exit_reason, exit_sec}. fwd: {60: price|None, 120:..., 180:...}.

    유효 forward point가 하나도 없으면(모두 None 또는 entry_price<=0) exit_sec=0으로 timeout 반환.
    """
    timeout_sec, tp_pct, sl_pct = EXIT_PARAMS.get(primary_signal, _DEFAULT)
    last_pct, last_sec = 0.0, 0
    for sec in (60, 120, 180):
        price = fwd.get(sec)
        if price is None or entry_price <= 0:
            continue
        pct = (price - entry_price) / entry_price
        last_pct, last_sec = pct, sec
        if pct <= sl_pct:
            return {"pnl_pct": sl_pct, "exit_reason": "stop_loss", "exit_sec": sec}
        if pct >= tp_pct:
            return {"pnl_pct": tp_pct, "exit_reason": "take_profit", "exit_sec": sec}
        if sec >= BE_PLUS_SEC and pct >= BE_PLUS_PCT:
            return {"pnl_pct": pct, "exit_reason": "be_plus", "exit_sec": sec}
        if sec >= timeout_sec:
            return {"pnl_pct": pct, "exit_reason": "timeout", "exit_sec": sec}
    return {"pnl_pct": last_pct, "exit_reason": "timeout", "exit_sec": last_sec}


def sweep_threshold(
    signals: list[dict], feature: str, candidates: list[float]
) -> list[dict]:
    """각 후보 임계값에 대해 feature>=threshold인 신호만 남겼을 때의 집계."""
    out = []
    for th in candidates:
        kept = [s for s in signals if s.get(feature) is not None and s[feature] >= th]
        n = len(kept)
        win = sum(1 for s in kept if s["pnl_pct"] > 0)
        out.append(
            {
                "threshold": th,
                "kept": n,
                "win_rate": win / n if n else 0.0,
                "pnl_sum": sum(s["pnl_pct"] for s in kept),
            }
        )
    return out


def infer_primary_signal(feat: dict) -> str:
    """context 피처로 primary signal을 추론한다.

    실제 발화 신호 타입이 scan_detail에 기록되지 않으므로 입력 게이트 조건으로 역추론.
    스캘핑 진입 조건: imbalance_ratio>=1.3 AND range_position<=0.4.
    두 조건 모두 충족할 경우 range_position 우선(더 구체적).
    이 추론은 simulate_exit_pnl의 파라미터 선택에만 영향을 준다.
    """
    pos = feat.get("range_position")
    imb = feat.get("imbalance_ratio")
    if pos is not None and pos <= 0.4:
        return "range_bottom_entry"
    if imb is not None and imb >= 1.3:
        return "orderbook_imbalance"
    return "default"


async def load_signals(db: "AsyncSession") -> tuple[list[dict], int]:  # type: ignore[name-defined]
    """scan_detail에서 라벨 가능한 scalping signal/entry 행을 로드하고 시뮬레이션 라벨을 붙인다.

    Returns:
        (signals, total_count)
        signals: 라벨 붙은 행 목록 (price_at_event + ≥1 forward price 존재 행만)
        total_count: strategy_type='scalping', phase IN ('signal','entry','signal_shadow') 전체 건수
    """
    import json as _json

    from sqlalchemy import func, select

    from app.domains.scan_detail.models import ScanDetail

    # 전체 건수 (라벨 유무 무관)
    count_q = select(func.count()).where(
        ScanDetail.strategy_type == "scalping",
        ScanDetail.phase.in_(["signal", "entry", "signal_shadow"]),
    )
    total_count: int = (await db.execute(count_q)).scalar_one()

    # 라벨 가능한 행: price_at_event IS NOT NULL + ≥1 forward price IS NOT NULL
    q = select(ScanDetail).where(
        ScanDetail.strategy_type == "scalping",
        ScanDetail.phase.in_(["signal", "entry", "signal_shadow"]),
        ScanDetail.context.isnot(None),
        ScanDetail.price_at_event.isnot(None),
        (
            ScanDetail.price_after_1m.isnot(None)
            | ScanDetail.price_after_2m.isnot(None)
            | ScanDetail.price_after_3m.isnot(None)
        ),
    )
    rows = list((await db.execute(q)).scalars().all())

    signals: list[dict] = []
    for row in rows:
        ctx = row.context
        if isinstance(ctx, str):
            try:
                ctx = _json.loads(ctx)
            except Exception:
                continue
        if not isinstance(ctx, dict):
            continue

        entry_price = row.price_at_event
        fwd = {
            60: row.price_after_1m,
            120: row.price_after_2m,
            180: row.price_after_3m,
        }
        primary_signal = infer_primary_signal(ctx)
        exit_info = simulate_exit_pnl(primary_signal, entry_price, fwd)
        signals.append(
            {
                **ctx,
                "primary_signal": primary_signal,
                "pnl_pct": exit_info["pnl_pct"],
                "exit_reason": exit_info["exit_reason"],
                "exit_sec": exit_info["exit_sec"],
                "phase": row.phase,
                "trading_mode": row.trading_mode,
                "stock_code": row.stock_code,
            }
        )
    return signals, total_count


def _percentile_candidates(
    values: list[float], percentiles: tuple = (10, 25, 50, 75, 90)
) -> list[float]:
    """비어있지 않은 값 목록에서 백분위 기반 후보 임계값을 도출한다 (중복 제거, 정렬)."""
    if not values:
        return []
    sorted_vals = sorted(values)
    n = len(sorted_vals)
    result = set()
    for p in percentiles:
        idx = max(0, min(n - 1, int(n * p / 100)))
        result.add(round(sorted_vals[idx], 4))
    return sorted(result)


def report(signals: list[dict], total_count: int) -> None:
    """분석 리포트를 stdout에 출력한다 (순수 함수, DB 없음).

    sweep_threshold 결과 해석 주의:
    feature>=threshold로 필터하므로, range_position 같은 '낮을수록 좋은' 피처는
    threshold를 높일수록 범위가 넓어진다(루즈닝). 컬럼 방향을 피처별로 해석할 것.
    """
    from datetime import datetime, timezone

    n = len(signals)
    coverage_pct = n / total_count * 100 if total_count else 0.0

    print(f"# 스캘핑 반사실적 분석")
    print(f"분석 시각: {datetime.now(timezone.utc).isoformat()}")
    print(f"라벨 모집단: {n}건 / 전체 {total_count}건 ({coverage_pct:.1f}% 커버리지)")

    shadow_count = sum(1 for s in signals if s.get("phase") == "signal_shadow")
    if shadow_count == 0:
        print("  ※ signal_shadow=0건 — 루즈닝 분석은 엔진 배포 후 데이터 축적 대기")

    # mock/real 분포
    mock_n = sum(1 for s in signals if s.get("trading_mode") == "mock")
    real_n = sum(1 for s in signals if s.get("trading_mode") == "real")
    other_n = n - mock_n - real_n
    print(
        f"mock={mock_n}건 / real={real_n}건"
        + (f" / 기타={other_n}건" if other_n else "")
    )

    if not signals:
        print("라벨 가능한 신호가 없습니다.")
        return

    print()

    # ── 베이스라인: 현행 라이브 임계값 ──
    print(
        "===== [1] 베이스라인 (현행 live 임계값: imbalance_ratio>=1.3 AND range_position<=0.4) ====="
    )
    baseline = [
        s
        for s in signals
        if (s.get("imbalance_ratio") or 0) >= 1.3
        and (s.get("range_position") or 1.0) <= 0.4
    ]
    if baseline:
        bl_win = sum(1 for s in baseline if s["pnl_pct"] > 0)
        bl_pnl = sum(s["pnl_pct"] for s in baseline)
        print(
            f"  건수={len(baseline)}, 승률={bl_win / len(baseline) * 100:.1f}%, pnl_sum={bl_pnl:+.4f}"
        )
    else:
        print("  (해당 없음)")

    print()

    # ── 유니버설 스윕 ──
    SWEEP_FEATURES = [
        "imbalance_ratio",
        "range_position",
        "range_width_pct",
        "exec_strength",
        "change_pct",
        "recent_60s_pct",
    ]
    print("===== [2] 유니버설 임계값 스윕 (feature>=threshold, 최소 10건 필터) =====")
    print(
        "  주의: range_position은 '낮을수록 range 하단' — threshold 높으면 루즈닝 방향"
    )
    for feat in SWEEP_FEATURES:
        vals = [s[feat] for s in signals if s.get(feat) is not None]
        if not vals:
            print(f"\n  [{feat}] 값 없음 — 스킵")
            continue
        candidates = _percentile_candidates(vals)
        if not candidates:
            continue
        rows = sweep_threshold(signals, feat, candidates)
        print(
            f"\n  [{feat}] 관찰범위 {min(vals):.4g} ~ {max(vals):.4g}  (n={len(vals)})"
        )
        print(
            f"  {'threshold':>12}  {'kept':>5}  {'win_rate':>9}  {'pnl_sum':>10}  {'best?':>5}"
        )

        # min-sample 충족 중 pnl_sum 최대 행 찾기
        eligible = [r for r in rows if r["kept"] >= 10]
        best_th = (
            max(eligible, key=lambda r: r["pnl_sum"])["threshold"] if eligible else None
        )

        for r in rows:
            mark = " ★" if (best_th is not None and r["threshold"] == best_th) else ""
            print(
                f"  {r['threshold']:>12.4f}  {r['kept']:>5}  {r['win_rate'] * 100:>8.1f}%  {r['pnl_sum']:>+10.4f}{mark}"
            )

    print()

    # ── 페어와이즈 그리드: imbalance_ratio × range_position ──
    print("===== [3] 페어와이즈 그리드: imbalance_ratio × range_position =====")
    imb_bins = [
        ("< 1.3", lambda v: v < 1.3),
        ("1.3-2.0", lambda v: 1.3 <= v < 2.0),
        ("2.0-3.0", lambda v: 2.0 <= v < 3.0),
        (">= 3.0", lambda v: v >= 3.0),
    ]
    rng_bins = [
        ("<= 0.2", lambda v: v <= 0.2),
        ("0.2-0.4", lambda v: 0.2 < v <= 0.4),
        ("0.4-0.6", lambda v: 0.4 < v <= 0.6),
        ("> 0.6", lambda v: v > 0.6),
    ]

    # 헤더
    col_w = 22
    header = f"{'imb \\ rng':<14}" + "".join(f"{rb[0]:>{col_w}}" for rb in rng_bins)
    print(header)
    print("-" * len(header))

    for ib_label, ib_fn in imb_bins:
        row_parts = [f"{ib_label:<14}"]
        for rb_label, rb_fn in rng_bins:
            cell = [
                s
                for s in signals
                if s.get("imbalance_ratio") is not None
                and s.get("range_position") is not None
                and ib_fn(s["imbalance_ratio"])
                and rb_fn(s["range_position"])
            ]
            if not cell:
                row_parts.append(f"{'—':>{col_w}}")
            else:
                wr = sum(1 for s in cell if s["pnl_pct"] > 0) / len(cell) * 100
                ps = sum(s["pnl_pct"] for s in cell)
                row_parts.append(f"n={len(cell)} {wr:.0f}% {ps:+.3f}".rjust(col_w))
        print("".join(row_parts))

    print()

    # ── 한계 사항 풋노트 ──
    print("===== [한계] =====")
    print("  - 커버리지 ~27%: price_at_event + forward price 존재 행만 라벨링")
    print("  - intrabar 3-포인트 근사 (60/120/180s): 실제 틱 청산과 오차 발생")
    print("  - primary_signal 추론 (context 피처 역추론): P&L 절대값에 편향 가능")
    print("  - signal_shadow 루즈닝 분석: 엔진 변경 배포 후 데이터 축적 시 재실행 필요")


async def main() -> None:
    import argparse
    import os

    import asyncio  # noqa: F401 (확인용 — asyncio.run은 __main__ 블록에서)

    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    p = argparse.ArgumentParser(description="스캘핑 반사실적 분석 리포트")
    p.add_argument("--days", type=int, default=None, help="최근 N일만 (기본: 전체)")
    p.add_argument(
        "--mode", choices=["mock", "real"], default=None, help="mock/real 필터"
    )
    args = p.parse_args()

    url = os.getenv("DATABASE_URL")
    if not url:
        pw = os.environ.get("POSTGRES_PASSWORD", "")
        url = f"postgresql+asyncpg://soronprfbs1227:{pw}@postgres:5432/auto_stock"
    engine = create_async_engine(url)
    sm = async_sessionmaker(engine, expire_on_commit=False)

    async with sm() as db:
        # --days 필터: load_signals 호출 전에 DB 레벨에서 적용하기 위해 내부 처리
        if args.days is not None or args.mode is not None:
            signals, total_count = await _load_signals_filtered(
                db, args.days, args.mode
            )
        else:
            signals, total_count = await load_signals(db)

    await engine.dispose()
    report(signals, total_count)


async def _load_signals_filtered(
    db: "AsyncSession",  # type: ignore[name-defined]
    days: int | None,
    mode: str | None,
) -> tuple[list[dict], int]:
    """--days / --mode 필터를 DB 쿼리에 주입하는 load_signals 변형."""
    import json as _json
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import func, select

    from app.domains.scan_detail.models import ScanDetail

    base_where = [
        ScanDetail.strategy_type == "scalping",
        ScanDetail.phase.in_(["signal", "entry", "signal_shadow"]),
    ]
    if days is not None:
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        base_where.append(ScanDetail.created_at >= cutoff)
    if mode is not None:
        base_where.append(ScanDetail.trading_mode == mode)

    total_count: int = (
        await db.execute(select(func.count()).where(*base_where))
    ).scalar_one()

    q = select(ScanDetail).where(
        *base_where,
        ScanDetail.context.isnot(None),
        ScanDetail.price_at_event.isnot(None),
        (
            ScanDetail.price_after_1m.isnot(None)
            | ScanDetail.price_after_2m.isnot(None)
            | ScanDetail.price_after_3m.isnot(None)
        ),
    )
    rows = list((await db.execute(q)).scalars().all())

    signals: list[dict] = []
    for row in rows:
        ctx = row.context
        if isinstance(ctx, str):
            try:
                ctx = _json.loads(ctx)
            except Exception:
                continue
        if not isinstance(ctx, dict):
            continue
        entry_price = row.price_at_event
        fwd = {
            60: row.price_after_1m,
            120: row.price_after_2m,
            180: row.price_after_3m,
        }
        primary_signal = infer_primary_signal(ctx)
        exit_info = simulate_exit_pnl(primary_signal, entry_price, fwd)
        signals.append(
            {
                **ctx,
                "primary_signal": primary_signal,
                "pnl_pct": exit_info["pnl_pct"],
                "exit_reason": exit_info["exit_reason"],
                "exit_sec": exit_info["exit_sec"],
                "phase": row.phase,
                "trading_mode": row.trading_mode,
                "stock_code": row.stock_code,
            }
        )
    return signals, total_count


if __name__ == "__main__":
    import asyncio

    asyncio.run(main())
