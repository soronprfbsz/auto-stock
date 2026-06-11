"""전략별 손익 + 청산/진입/시간대/지표 상관 분석.

auto-stock-api 컨테이너 안에서 실행한다 (app 모듈 + DB 접근 필요):
    docker cp analyze_strategy_pnl.py auto-stock-api:/app/
    docker exec -w /app auto-stock-api python analyze_strategy_pnl.py

옵션:
    --days N        최근 N일 매수만 (기본: 전체)
    --strategy S    특정 전략만
    --indicators    scan_detail context 지표 상관 분석 포함 (느림, 표본 작으면 생략)
    --include-mock  mock 거래 포함 (기본: real-only — mock은 유령체결로 튜닝에 부정확)

출력은 strategy-tuning.md 작성용 원자료. 해석/판정은 사람/Claude이 한다.
"""

import argparse
import asyncio
import os
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.domains.trade.models import Trade
from app.domains.trade.services import TradeService


def _fmt_pct(x: float) -> str:
    return f"{x * 100:+.2f}%"


# 튜닝은 real 거래만 사용한다(mock은 유령체결·정산지연으로 부정확). --include-mock 로 해제.
_REAL_ONLY = True


async def _load_trades(db: AsyncSession, strategy: str | None) -> list[Trade]:
    """filled 거래 로드 (기본 real-only). LIFO는 과거 매수 스택이 필요하므로 항상 전체를 넘기고,
    --days 필터는 매칭 후 매도 created_at 기준으로 analyze()에서 적용한다."""
    q = select(Trade).where(Trade.status == "filled")
    if _REAL_ONLY:
        q = q.where(Trade.trading_mode == "real")
    if strategy:
        q = q.where(Trade.strategy_type == strategy)
    return list((await db.execute(q)).scalars().all())


def _flatten(d: dict, prefix: str = "") -> dict[str, float]:
    """중첩 dict를 점표기 키의 숫자 leaf로 평탄화. bool 제외.

    auto-stock candidate context는 핵심 지표(high_change_pct, trading_value, pullback_pct)를
    score_components 하위에 둔다 → top-level만 보면 0개가 잡힌다.
    """
    out: dict[str, float] = {}
    for k, v in d.items():
        key = f"{prefix}{k}"
        if isinstance(v, bool):
            continue
        if isinstance(v, (int, float)):
            out[key] = float(v)
        elif isinstance(v, dict):
            out.update(_flatten(v, f"{key}."))
    return out


def _tercile_winrate(wins: list[float], losses: list[float]) -> str:
    """승/패 표본의 지표값을 합쳐 tercile(저/중/고)로 나누고 구간별 승률을 보여준다.

    고정 임계값을 강요하지 않으면서 단조 방향성(클수록 좋음/나쁨)을 드러낸다.
    경계값을 함께 출력하므로 게이트 임계값(예: 0.12)과 비교 가능.
    """
    tagged = [(v, 1) for v in wins] + [(v, 0) for v in losses]
    if len(tagged) < 6:
        return ""
    tagged.sort(key=lambda x: x[0])
    n = len(tagged)
    b1, b2 = tagged[n // 3][0], tagged[2 * n // 3][0]
    buckets = [[], [], []]
    for v, w in tagged:
        idx = 0 if v <= b1 else (1 if v <= b2 else 2)
        buckets[idx].append(w)
    parts = []
    for i, label in enumerate(("저", "중", "고")):
        b = buckets[i]
        if b:
            parts.append(f"{label}({len(b)}) {sum(b) / len(b) * 100:.0f}%")
    return f"경계 {b1:.4g}/{b2:.4g} → " + " · ".join(parts)


def _summary(matches: list[dict]) -> dict:
    if not matches:
        return {"n": 0}
    win = sum(1 for m in matches if m["profit"] > 0)
    total = sum(m["profit"] for m in matches)
    avg_rate = sum(m["rate"] for m in matches) / len(matches)
    return {
        "n": len(matches),
        "win": win,
        "loss": len(matches) - win,
        "win_rate": win / len(matches),
        "avg_rate": avg_rate,
        "total_pnl": total,
    }


async def analyze(
    db: AsyncSession, days: int | None, strategy: str | None, indicators: bool
) -> None:
    rows = await _load_trades(db, strategy)
    print(f"# 분석 시각: {datetime.now(timezone.utc).isoformat()}")
    print(
        f"총 filled 거래: {len(rows)}건"
        + (f" (최근 {days}일 매도 기준)" if days else "")
    )

    by_key: dict[tuple[str, str], list[Trade]] = defaultdict(list)
    for t in rows:
        by_key[(t.strategy_type or "?", t.trading_mode or "?")].append(t)

    # ── 1. 전략×모드별 종결손익 ──
    print("\n===== [1] 전략×모드별 종결손익 (LIFO) =====")
    print(
        f"{'전략':<14}{'모드':<6}{'종결':>5}{'승':>4}{'패':>4}{'승률':>7}{'평균률':>9}{'합계P&L':>12}"
    )
    strat_matches: dict[str, list[dict]] = defaultdict(list)
    for (strat, mode), trades in sorted(by_key.items()):
        matches = TradeService._lifo_match(trades)
        if days:
            cutoff = datetime.now(timezone.utc) - timedelta(days=days)
            matches = [
                m
                for m in matches
                if (m.get("created_at") or datetime.min.replace(tzinfo=timezone.utc))
                >= cutoff
            ]
        s = _summary(matches)
        if not s["n"]:
            continue
        print(
            f"{strat:<14}{mode:<6}{s['n']:>5}{s['win']:>4}{s['loss']:>4}"
            f"{s['win_rate'] * 100:>6.0f}%{_fmt_pct(s['avg_rate']):>9}{s['total_pnl']:>12,}"
        )
        strat_matches[strat].extend(matches)

    # ── 2. 전략별 통합 ──
    print(
        f"\n===== [2] 전략별 통합 ({'real-only' if _REAL_ONLY else 'mock+real'}) ====="
    )
    for strat, matches in sorted(strat_matches.items()):
        s = _summary(matches)
        if not s["n"]:
            continue
        print(
            f"  {strat:<14} 종결 {s['n']:>3} | 승률 {s['win_rate'] * 100:>4.0f}% | "
            f"평균 {_fmt_pct(s['avg_rate'])} | 합계 {s['total_pnl']:>+12,}"
        )

    # ── 3. 청산사유 ──
    print("\n===== [3] 전략별 청산사유 (sell trade_reason → 손익) =====")
    sells = [t for t in rows if t.side == "sell"]
    for strat, matches in sorted(strat_matches.items()):
        by_sellid = {m["sell_trade_id"]: m for m in matches}
        reason_stats: dict[str, list[dict]] = defaultdict(list)
        for t in sells:
            if (t.strategy_type or "?") == strat and t.id in by_sellid:
                reason = (t.trade_reason or "?").split("(")[0].strip()[:26]
                reason_stats[reason].append(by_sellid[t.id])
        if not reason_stats:
            continue
        print(f"\n  [{strat}]")
        for reason, ms in sorted(
            reason_stats.items(), key=lambda kv: sum(x["profit"] for x in kv[1])
        ):
            win = sum(1 for m in ms if m["profit"] > 0)
            print(
                f"    {reason:<28}{len(ms):>3}건 승률 {win / len(ms) * 100:>3.0f}% 합계 {sum(m['profit'] for m in ms):>+11,}"
            )

    # ── 4. 진입신호 ──
    print("\n===== [4] 전략별 진입신호 (buy trade_reason 건수) =====")
    buy_by_strat: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for t in rows:
        if t.side == "buy":
            buy_by_strat[t.strategy_type or "?"][
                (t.trade_reason or "?").split("(")[0].strip()[:24]
            ] += 1
    for strat, reasons in sorted(buy_by_strat.items()):
        print(
            f"  {strat:<14} "
            + ", ".join(
                f"{r}={c}" for r, c in sorted(reasons.items(), key=lambda x: -x[1])
            )
        )

    # ── 5. 시간대 ──
    print("\n===== [5] 전략별 시간대(매도 KST hour) 손익 =====")
    from app.common.market.timezone import KST

    for strat, matches in sorted(strat_matches.items()):
        by_sellid = {m["sell_trade_id"]: m for m in matches}
        hour_stats: dict[int, list[dict]] = defaultdict(list)
        for t in sells:
            if (t.strategy_type or "?") == strat and t.id in by_sellid:
                dt = t.executed_at or t.created_at
                if dt:
                    hour_stats[dt.astimezone(KST).hour].append(by_sellid[t.id])
        if not hour_stats:
            continue
        cells = [
            f"{hr}시:{len(ms)}건/{sum(1 for m in ms if m['profit'] > 0) / len(ms) * 100:.0f}%/{sum(m['profit'] for m in ms):+,}"
            for hr, ms in sorted(hour_stats.items())
        ]
        print(f"  [{strat}] " + " | ".join(cells))

    # ── R. 재진입 분석 (같은 종목 반복 진입의 손익 구조) ──
    _reentry_analysis(strat_matches)

    # ── G. 게이트 차단 현황 (진입 게이트 평가용) ──
    await _gate_phase_counts(db, days)

    # ── GE. 게이트 효용성 (막힌 틱 forward — 헛수고 vs 유의미) ──
    await _gate_efficacy(db, days)

    # ── 6. 지표 상관 (옵션) ──
    if indicators:
        await _indicator_correlation(db, strat_matches, rows)


def _reentry_analysis(strat_matches: dict[str, list[dict]]) -> None:
    """같은 종목 반복 진입(round-trip)의 손익 구조 분석.

    Why: 스캘핑/데이트레이딩처럼 같은 종목을 하루에 여러 번 사고파는 전략은,
    승률은 평탄해도 재진입 깊이가 깊어질수록 기대값이 무너져 누적 손실이 커진다.
    이 패턴은 candidate 지표 상관([6])에는 안 잡히므로 별도로 본다.
    직접 튜닝 레버: max_daily_entries_per_stock(0=무제한), reentry_cooldown_sec.
    """
    print("\n===== [R] 재진입 분석 (종목별 진입횟수 × 진입순번 기대값) =====")
    print(
        "  진입 1회뿐인 전략(종가군/스윙)은 의미 없음 — 재진입형(스캘핑/데이트레이딩) 위주로 본다."
    )
    for strat, matches in sorted(strat_matches.items()):
        by_stock: dict[str, list[dict]] = defaultdict(list)
        for m in matches:
            by_stock[m["stock_code"]].append(m)
        for code in by_stock:
            by_stock[code].sort(
                key=lambda x: (
                    x.get("created_at") or datetime.min.replace(tzinfo=timezone.utc)
                )
            )
        max_rounds = max((len(v) for v in by_stock.values()), default=0)
        if max_rounds < 2:
            continue  # 재진입 없는 전략 스킵
        # 진입횟수 버킷
        buckets: dict[str, list[int]] = {
            "1회": [],
            "2-3회": [],
            "4-6회": [],
            "7회+": [],
        }
        for ms in by_stock.values():
            n = len(ms)
            key = (
                "1회"
                if n == 1
                else "2-3회"
                if n <= 3
                else "4-6회"
                if n <= 6
                else "7회+"
            )
            buckets[key].extend(m["profit"] for m in ms)
        print(f"\n  [{strat}] 종목 {len(by_stock)}개, 최대 재진입 {max_rounds}회")
        for key, profs in buckets.items():
            if not profs:
                continue
            win = sum(1 for p in profs if p > 0)
            print(
                f"    진입{key:<6} round {len(profs):>3} 승률 {win / len(profs) * 100:>3.0f}% 누적 {sum(profs):>+11,}"
            )
        # 진입 순번별 기대값 (1번째 vs 2번째 ... 7+)
        seq: dict[int, list[int]] = defaultdict(list)
        for ms in by_stock.values():
            for i, m in enumerate(ms, start=1):
                seq[min(i, 7)].append(m["profit"])
        seq_cells = []
        for k in sorted(seq):
            profs = seq[k]
            win = sum(1 for p in profs if p > 0)
            label = f"{k}번" if k < 7 else "7번+"
            seq_cells.append(
                f"{label}:{len(profs)}건/{win / len(profs) * 100:.0f}%/{sum(profs) // max(1, len(profs)):+,}avg"
            )
        print("    순번별 기대값: " + " | ".join(seq_cells))
        # 다진입(4회+) 종목 누적 손익 — 재진입 캡의 잠재 효과 추정용
        multi = [(c, ms) for c, ms in by_stock.items() if len(ms) >= 4]
        if multi:
            multi_net = sum(m["profit"] for _, ms in multi for m in ms)
            print(
                f"    다진입(4회+) {len(multi)}종목 누적 {multi_net:>+11,} ← 재진입 캡 잠재 회피 대상"
            )


async def _gate_phase_counts(db: AsyncSession, days: int | None) -> None:
    """전략별 scan_detail phase 분포 — 게이트가 실제로 차단하는지 평가용.

    candidate(후보) 대비 quality_block/entry_rejected(차단) 비율로 게이트 작동도를 본다.
    후보 대비 차단 0건이면 사실상 미작동 게이트(제거 후보).
    """
    from sqlalchemy import func

    from app.domains.scan_detail.models import ScanDetail

    print("\n===== [G] 전략별 게이트 phase 분포 (차단 작동도) =====")
    q = select(ScanDetail.strategy_type, ScanDetail.phase, func.count()).group_by(
        ScanDetail.strategy_type, ScanDetail.phase
    )
    if _REAL_ONLY:
        q = q.where(ScanDetail.trading_mode == "real")
    if days:
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        q = q.where(ScanDetail.created_at >= cutoff)
    rows = (await db.execute(q)).all()
    by_strat: dict[str, dict[str, int]] = defaultdict(dict)
    for strat, phase, cnt in rows:
        by_strat[strat or "?"][phase or "?"] = cnt
    for strat in sorted(by_strat):
        phases = by_strat[strat]
        # 흔한 phase 우선 정렬
        ordered = sorted(phases.items(), key=lambda x: -x[1])
        print(f"  [{strat}] " + " | ".join(f"{p}={c:,}" for p, c in ordered))


async def _gate_efficacy(db: AsyncSession, days: int | None) -> None:
    """[GE] 게이트 효용성 — entry_rejected 막힌 틱의 forward 수익률.

    막은 건 롱 진입이므로, 막은 틱이 평균적으로 내렸으면 게이트가 손실을 피한 것(②유의미·유지),
    올랐으면 과차단(①헛수고 후보·완화 검토). 단순 forward(+60/120/180s) 수익률이라 청산룰
    (TP/SL/timeout) P&L의 근사다 — 정밀 검증은 counterfactual_scalping.py. 게이트 간 상대
    비교에는 충분. pct_drop은 -0.6%(스캘핑 SL 수준) 이하로 떨어진 비율.
    """
    from sqlalchemy import text

    print("\n===== [GE] 게이트 효용성 (entry_rejected 막힌 틱 forward) =====")
    print(
        "  막은 틱 평균 −·손절도달↑ = 정당(유지) / + = 과차단(헛수고 후보). 단순 forward라 청산룰 P&L 근사."
    )
    params: dict = {}
    cutoff_clause = ""
    if days:
        params["cutoff"] = datetime.now(timezone.utc) - timedelta(days=days)
        cutoff_clause = "AND created_at >= :cutoff"
    real_clause = "AND trading_mode = 'real'" if _REAL_ONLY else ""
    sql = text(
        f"""
        SELECT strategy_type AS strat, split_part(block_reason, '(', 1) AS gate, count(*) AS n,
          round(avg((COALESCE(price_after_3m, price_after_2m, price_after_1m) - price_at_event)::numeric
                / price_at_event * 100), 3) AS avg_fwd_pct,
          round((count(*) FILTER (WHERE COALESCE(price_after_3m, price_after_2m, price_after_1m) > price_at_event)::numeric
                / count(*) * 100), 0) AS pct_up,
          round((count(*) FILTER (WHERE (COALESCE(price_after_3m, price_after_2m, price_after_1m) - price_at_event)::numeric
                / price_at_event <= -0.006)::numeric / count(*) * 100), 0) AS pct_drop
        FROM scan_detail
        WHERE phase = 'entry_rejected' AND price_at_event > 0
          AND COALESCE(price_after_3m, price_after_2m, price_after_1m) IS NOT NULL
          {cutoff_clause}
          {real_clause}
        GROUP BY 1, 2 HAVING count(*) >= 30
        ORDER BY 1, 4
        """
    )
    rows = (await db.execute(sql, params)).all()
    if not rows:
        print("  라벨된 entry_rejected 표본 부족(30건↑ 게이트 없음).")
        return
    by_strat: dict[str, list] = defaultdict(list)
    for r in rows:
        by_strat[r.strat or "?"].append(r)
    for strat in sorted(by_strat):
        print(f"\n  [{strat}]")
        print(
            f"    {'gate':<20}{'n':>6}{'avg_fwd%':>10}{'상승%':>7}{'≤-0.6%':>8}  판정"
        )
        for r in by_strat[strat]:
            verdict = "⚠ 과차단?" if float(r.avg_fwd_pct) >= 0 else "정당"
            print(
                f"    {r.gate:<20}{r.n:>6}{float(r.avg_fwd_pct):>+10.3f}"
                f"{float(r.pct_up):>6.0f}%{float(r.pct_drop):>7.0f}%  {verdict}"
            )


async def _indicator_correlation(
    db: AsyncSession, strat_matches: dict[str, list[dict]], rows: list[Trade]
) -> None:
    """매수 시점 scan_detail candidate context의 숫자 지표를 승/패와 상관 분석.

    주의(메모리 참고): entry phase context는 _restored 마커가 섞여 raw 지표가 비어있을 수 있다.
    raw 지표는 candidate phase에서 가져온다. 매칭: (stock_code, strategy_type) + 매수 직전 candidate.
    표본이 작으면 방향성만 참고하고 결론 내지 말 것.
    """
    import json as _json

    from app.domains.scan_detail.models import ScanDetail

    print("\n===== [6] 지표 상관 분석 (candidate context, 승 vs 패 평균) =====")
    print("주의: 표본 작으면 방향성만 참고. 50건↑에서 신뢰.")

    # 종목+전략별 candidate scan_detail 미리 로드 (기본 real-only)
    cand_q = select(ScanDetail).where(ScanDetail.phase == "candidate")
    if _REAL_ONLY:
        cand_q = cand_q.where(ScanDetail.trading_mode == "real")
    sds = list(
        (await db.execute(cand_q.order_by(ScanDetail.created_at.asc()))).scalars().all()
    )
    cand_by_key: dict[tuple[str, str], list] = defaultdict(list)
    for sd in sds:
        cand_by_key[(sd.stock_code, sd.strategy_type or "?")].append(sd)

    # 매수 trade를 다시 로드 (sell_trade_id로는 buy 시점을 못 찾으니, stock+strategy로 근사)
    buys_by_key: dict[tuple[str, str], list[Trade]] = defaultdict(list)
    for t in rows:
        if t.side == "buy":
            buys_by_key[(t.stock_code, t.strategy_type or "?")].append(t)
    for k in buys_by_key:
        buys_by_key[k].sort(
            key=lambda t: t.created_at or datetime.min.replace(tzinfo=timezone.utc)
        )

    for strat, matches in sorted(strat_matches.items()):
        # 각 종결(매도)을 그 종목의 매수 직전 candidate context에 매핑 — 근사 매칭
        win_vals: dict[str, list[float]] = defaultdict(list)
        loss_vals: dict[str, list[float]] = defaultdict(list)
        matched_n = 0
        for m in matches:
            code = m["stock_code"]
            cands = cand_by_key.get((code, strat), [])
            if not cands:
                continue
            sell_dt = m.get("created_at")
            # 매도 시점 이전의 가장 가까운 candidate
            prior = [
                c
                for c in cands
                if c.created_at and (not sell_dt or c.created_at <= sell_dt)
            ]
            cand = prior[-1] if prior else cands[0]
            ctx = cand.context
            if isinstance(ctx, str):
                try:
                    ctx = _json.loads(ctx)
                except Exception:
                    continue
            if not isinstance(ctx, dict):
                continue
            matched_n += 1
            # 중첩 dict(score_components 등)까지 평탄화해서 모든 숫자 leaf 추출.
            # auto-stock은 high_change_pct·trading_value·pullback_pct를 score_components 안에 둔다.
            flat = _flatten(ctx)
            is_win = m["profit"] > 0
            for key, val in flat.items():
                (win_vals if is_win else loss_vals)[key].append(val)
        if matched_n < 5:
            print(f"\n  [{strat}] candidate 매칭 {matched_n}건 — 표본 부족, 생략")
            continue
        print(f"\n  [{strat}] candidate 매칭 {matched_n}건")
        all_keys = set(win_vals) | set(loss_vals)
        rows_out = []
        for key in sorted(all_keys):
            w = win_vals.get(key, [])
            ll = loss_vals.get(key, [])
            if len(w) + len(ll) < matched_n * 0.5:  # 절반 미만에만 존재하는 지표는 스킵
                continue
            wm = sum(w) / len(w) if w else float("nan")
            lm = sum(ll) / len(ll) if ll else float("nan")
            if w and ll and lm != 0:
                sep = abs(wm - lm) / (abs(lm) + 1e-9)
            else:
                sep = 0.0
            rows_out.append((sep, key, wm, lm, w, ll))
        # 승/패 평균 차이가 큰 순으로 정렬 → 유의미 후보 상단
        for sep, key, wm, lm, w, ll in sorted(
            rows_out, key=lambda r: r[0], reverse=True
        )[:12]:
            print(
                f"    {key:<26} 승({len(w)}) {wm:>13.3f} | 패({len(ll)}) {lm:>13.3f} | 격차 {sep * 100:>5.0f}%"
            )
            # tercile 승률: 방향성(클수록 좋음/나쁨)을 고정 경계 없이 보여준다.
            tline = _tercile_winrate(w, ll)
            if tline:
                print(f"        {tline}")


async def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--days", type=int, default=None)
    p.add_argument("--strategy", type=str, default=None)
    p.add_argument("--indicators", action="store_true")
    p.add_argument(
        "--include-mock",
        action="store_true",
        help="mock 거래까지 포함(기본 real-only — mock은 유령체결로 튜닝 부정확)",
    )
    args = p.parse_args()
    global _REAL_ONLY
    _REAL_ONLY = not args.include_mock

    url = os.getenv("DATABASE_URL")
    if not url:
        pw = os.environ.get("POSTGRES_PASSWORD", "")
        url = f"postgresql+asyncpg://soronprfbs1227:{pw}@postgres:5432/auto_stock"
    engine = create_async_engine(url)
    sm = async_sessionmaker(engine, expire_on_commit=False)
    async with sm() as db:
        await analyze(db, args.days, args.strategy, args.indicators)
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
