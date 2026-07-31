"""Stage 1 — daytrading 유니버스 스냅샷의 일별 횡단면 IC 분석.

`universe_snapshot` phase(스캐너가 게이트 판정과 무관하게 종목-일 1회 적재) + 장마감
라벨(`context.labels`)을 읽어, **피처가 그날의 승자를 줄 세울 수 있는가**를 검정한다.

왜 이 도구가 필요한가: daytrading 퍼널에는 후보를 줄 세우는 축이 하나도 없었고
(scan_detail.score 118,212행 전부 NULL·진입은 틱 선착순), 그래서 어떤 분석을 돌려도
산출물이 "나쁜 신호 거르기"만 나왔다. 반면 후보 풀 안에는 매 거래일 오르는 종목이
있었다(61/61일 일별 best 양수). 즉 재료는 있고 고르는 축이 없다 — 이 스크립트는
"어떤 피처가 그 축이 될 수 있는가"에 답한다.

**pooled 회귀를 쓰지 않는다.** 하락장에는 모든 forward 가 음수라 전체를 뭉쳐 회귀하면
시장 방향을 피처 효과로 오인한다. 대신 **하루 안에서** 피처 순위와 수익률 순위의
Spearman 상관(=일별 IC)을 구하고, 그 일별 IC 들의 평균을 t 검정한다. 유효 표본은
종목-일이 아니라 **거래일 수**다 — 종목-일은 일별 IC 하나의 정밀도를 올릴 뿐이다.

auto-stock-api 컨테이너에서 실행:
    docker cp universe_ic.py auto-stock-api:/app/uic.py
    docker exec -w /app auto-stock-api python uic.py
옵션: --label ret_close_pct|ret_1400_pct|mfe_pct|mae_pct (기본 ret_close_pct)
      --days N (기본 전체) / --mode real|mock|all (기본 real) / --min-per-day N (기본 8)
      --gate-passed-only (게이트 통과분만 — 실제 진입 가능 집합에서의 IC)

판정 기준(docs/strategy-tuning.md 사전 등록): 일별 IC 평균의 t>2 **and** 주별 분해에서
4주 중 3주 이상 부호 동일 → Stage 2 shadow 진행. 전 피처 IC≈0 → "가격 피처로는 선별
불가" 확정 → 휴면.

한계:
  ① 라벨은 청산룰을 통과한 실현손익이 아니라 원경로다 — 랭킹 검증용이지 "이 스코어로
     얼마 벌었다"의 근거가 아니다(그건 Stage 2 shadow 가 답한다).
  ② 종목-일 1회 스냅샷이라 종목마다 관측 시각이 다르다. `snapshot_min` 을 함께 출력해
     시각 편중을 볼 수 있게 했으나 통제하지는 않는다.
  ③ 희소 이진 피처(has_disclosure)는 IC 가 아니라 그룹 비교로 따로 출력한다.
  ④ 같은 데이터에서 피처를 고르면 과적합이다 — 피처 목록은 사전 등록돼 있고, 이
     스크립트는 그 목록만 본다.
"""

import argparse
import asyncio
import math
import os
from collections import defaultdict

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

# 사전 등록된 연속형 피처 (docs/strategy-tuning.md §Stage 0 사전 등록 규약)
# (context 키, 방향 가설) — 방향은 해석용 메모일 뿐 검정에 쓰지 않는다.
FEATURES = [
    ("change_rate", "등락률 — 높을수록 나쁨(고정 손절과 상호작용)"),
    ("volume_ratio", "RVOL-TOD — 카탈리스트 프록시, 높을수록 좋음 가설"),
    ("volume", "당일 누적 거래량(원자료)"),
    ("trading_value", "거래대금 — 유동성 (게이트 통과분만 값 존재)"),
    ("spread_pct", "스프레드 — 좁을수록 좋음 (게이트 통과분만 값 존재)"),
    ("round_gap_pct", "어림수까지 거리/그리드 — 가까울수록 나쁨 가설(처분 트리거)"),
    ("universe_rank", "유니버스 내 순위 — 낮을수록 상위"),
    ("snapshot_min", "관측 시각(통제 변수 — 유의하면 다른 피처 해석에 주의)"),
]

BINARY_FEATURES = [("has_disclosure", "최근 3일 공시 유무")]

# 종목-일당 1행만 — 장중 재시작이면 `_snapshot_codes`(인메모리)가 비어 같은 종목이
# 다시 기록되고, 그러면 그 종목이 일별 IC 에서 이중 가중된다. 첫 관측만 채택한다.
ROWS_SQL = """
SELECT DISTINCT ON (d, stock_code)
       (created_at AT TIME ZONE 'Asia/Seoul')::date AS d,
       stock_code, context
FROM scan_detail
WHERE strategy_type = 'daytrading'
  AND phase = 'universe_snapshot'
  AND context ? 'labels'
  {mode_clause}
  {days_clause}
ORDER BY d, stock_code, created_at
"""


def spearman(xs: list[float], ys: list[float]) -> float | None:
    """순위 상관. 동점은 평균 순위로 처리한다."""
    n = len(xs)
    if n < 3:
        return None

    def ranks(vals: list[float]) -> list[float]:
        order = sorted(range(n), key=lambda i: vals[i])
        out = [0.0] * n
        i = 0
        while i < n:
            j = i
            while j + 1 < n and vals[order[j + 1]] == vals[order[i]]:
                j += 1
            avg = (i + j) / 2 + 1
            for k in range(i, j + 1):
                out[order[k]] = avg
            i = j + 1
        return out

    rx, ry = ranks(xs), ranks(ys)
    mx, my = sum(rx) / n, sum(ry) / n
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    dx = math.sqrt(sum((a - mx) ** 2 for a in rx))
    dy = math.sqrt(sum((b - my) ** 2 for b in ry))
    if dx == 0 or dy == 0:
        return None
    return num / (dx * dy)


def t_stat(vals: list[float]) -> tuple[float, float, float]:
    """(평균, 표준편차, t). 표본이 2 미만이면 t=0."""
    n = len(vals)
    if n < 2:
        return (vals[0] if vals else 0.0), 0.0, 0.0
    mean = sum(vals) / n
    sd = math.sqrt(sum((v - mean) ** 2 for v in vals) / (n - 1))
    # `sd == 0` 으로만 막으면 부동소수점 잔차(예 3.9e-17)를 놓쳐 t 가 1e16 으로 폭발하고
    # 판정표에 ★통과후보로 찍힌다 — 이 도구가 막으려는 바로 그 종류의 거짓 양성이다.
    # IC 는 [-1,1] 이므로 절대 하한이 안전하다.
    if sd < 1e-12:
        return mean, 0.0, 0.0
    return mean, sd, mean / (sd / math.sqrt(n))


def iso_week(d) -> str:
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


async def main() -> None:
    ap = argparse.ArgumentParser()
    # 기본이 15:00 인 이유: 라이브 `force_exit_start=15:00` 이라 전략이 실제로 보유하는
    # 마지막 시각이다. 종가(15:30)까지는 전략이 들고 있지 않는 구간을 포함한다.
    ap.add_argument("--label", default="ret_1500_pct")
    ap.add_argument("--days", type=int, default=0)
    ap.add_argument("--mode", choices=["real", "mock", "all"], default="real")
    ap.add_argument(
        "--min-per-day", type=int, default=8, help="이 종목 수 미만인 날은 IC 계산 제외"
    )
    ap.add_argument("--gate-passed-only", action="store_true")
    args = ap.parse_args()

    url = os.getenv("DATABASE_URL")
    if not url:
        pw = os.environ.get("POSTGRES_PASSWORD", "")
        url = f"postgresql+asyncpg://soronprfbs1227:{pw}@postgres:5432/auto_stock"
    engine = create_async_engine(url)
    sm = async_sessionmaker(engine, expire_on_commit=False)

    sql = ROWS_SQL.format(
        mode_clause="" if args.mode == "all" else f"AND trading_mode = '{args.mode}'",
        days_clause=f"AND created_at >= now() - interval '{args.days} days'"
        if args.days
        else "",
    )

    async with sm() as db:
        rows = (await db.execute(text(sql))).mappings().all()
        await db.commit()  # SELECT 만 해도 트랜잭션이 열린다 — idle-in-transaction 방지
    await engine.dispose()

    by_day: dict[object, list[dict]] = defaultdict(list)
    for r in rows:
        ctx = r["context"] or {}
        labels = ctx.get("labels") or {}
        y = labels.get(args.label)
        if y is None:
            continue
        if args.gate_passed_only and ctx.get("gate") != "passed":
            continue
        by_day[r["d"]].append({"ctx": ctx, "y": float(y)})

    days = sorted(by_day)
    usable = [d for d in days if len(by_day[d]) >= args.min_per_day]

    print(
        f"===== Stage 1 횡단면 IC — label={args.label} mode={args.mode}"
        f"{' gate=passed' if args.gate_passed_only else ''} ====="
    )
    print(
        f"라벨 보유 종목-일 {sum(len(v) for v in by_day.values())} / 거래일 {len(days)}"
        f" (종목 {args.min_per_day}개 이상인 유효일 {len(usable)})"
    )
    if len(usable) < 20:
        print(
            f"⚠ 유효 거래일 {len(usable)}일 — 사전 등록 기준(20~30거래일) 미달. 판정하지 말 것."
        )
    med_n = sorted(len(by_day[d]) for d in usable)[len(usable) // 2] if usable else 0
    print(
        f"일별 종목수: 중앙 {med_n}"
        f" / 최소 {min((len(by_day[d]) for d in usable), default=0)}"
        f" / 최대 {max((len(by_day[d]) for d in usable), default=0)}"
    )
    if usable and med_n > 1:
        # 검출력 고지 — 일별 IC 의 표준편차는 대략 1/√(n−1). 거래일 D 에서 t>2 를 넘으려면
        # 평균 IC 가 최소 이 정도는 돼야 한다. 이보다 작은 진짜 효과는 "없다"가 아니라
        # "이 표본으로는 못 본다"이다(귀무 기각 실패 ≠ 부재 증명).
        need = 2 * (1 / math.sqrt(med_n - 1)) / math.sqrt(len(usable))
        print(
            f"검출 한계: t>2 에 필요한 평균 IC ≈ {need:.3f} — 그보다 작은 효과는 이 표본으로 기각도 채택도 못 한다."
        )
        print(
            f"다중검정: 피처 {len(FEATURES)}개를 동시에 보므로 t>2 하나만으로는 부족(우연 기대 {len(FEATURES) * 0.05:.1f}개)."
        )

    print(
        f"\n{'피처':18}{'유효일':>6}{'평균IC':>9}{'표준편차':>9}{'t':>7}{'주부호일치':>11}  판정"
    )
    print("-" * 78)
    for key, note in FEATURES:
        ics: list[tuple[object, float]] = []
        for d in usable:
            pairs = [(row["ctx"].get(key), row["y"]) for row in by_day[d]]
            pairs = [(float(x), y) for x, y in pairs if x is not None]
            if len(pairs) < args.min_per_day:
                continue
            ic = spearman([p[0] for p in pairs], [p[1] for p in pairs])
            if ic is not None:
                ics.append((d, ic))
        if len(ics) < 2:
            print(f"{key:18}{len(ics):>6}{'—':>9}{'—':>9}{'—':>7}{'—':>11}  표본부족")
            continue
        vals = [v for _, v in ics]
        mean, sd, t = t_stat(vals)
        weekly: dict[str, list[float]] = defaultdict(list)
        for d, v in ics:
            weekly[iso_week(d)].append(v)
        wk_signs = [1 if sum(v) / len(v) > 0 else -1 for v in weekly.values()]
        agree = max(wk_signs.count(1), wk_signs.count(-1)) if wk_signs else 0
        verdict = "★통과후보" if abs(t) > 2 and agree >= 3 and len(weekly) >= 4 else ""
        print(
            f"{key:18}{len(ics):>6}{mean:>9.4f}{sd:>9.4f}{t:>7.2f}{f'{agree}/{len(weekly)}':>11}  {verdict}"
        )
    print("\n(방향 메모)")
    for key, note in FEATURES:
        print(f"  - {key}: {note}")

    print(f"\n----- 이진 피처(그룹 비교, IC 아님) — label={args.label} -----")
    for key, note in BINARY_FEATURES:
        pos = [row["y"] for d in usable for row in by_day[d] if row["ctx"].get(key)]
        neg = [
            row["y"]
            for d in usable
            for row in by_day[d]
            if row["ctx"].get(key) is False
        ]
        if len(pos) < 10:
            print(f"  {key}: 有 n={len(pos)} — 표본 부족(10 미만)")
            continue
        pm = sum(pos) / len(pos)
        nm = sum(neg) / len(neg) if neg else 0.0
        print(
            f"  {key}: 有 n={len(pos)} 평균 {pm * 100:+.3f}% / 無 n={len(neg)} 평균 {nm * 100:+.3f}%"
            f" → 차이 {(pm - nm) * 100:+.3f}%p   ({note})"
        )

    print("\n----- 게이트별 라벨 분포(참고 — 게이트가 실제로 나쁜 것을 걸렀는가) -----")
    by_gate: dict[str, list[float]] = defaultdict(list)
    for d in usable:
        for row in by_day[d]:
            by_gate[str(row["ctx"].get("gate"))].append(row["y"])
    for g, ys in sorted(by_gate.items(), key=lambda kv: -len(kv[1])):
        if len(ys) < 10:
            continue
        print(
            f"  {g:16} n={len(ys):>5}  평균 {sum(ys) / len(ys) * 100:+.3f}%"
            f"  상승 {100 * sum(1 for y in ys if y > 0) / len(ys):.1f}%"
        )

    print("\n===== [한계] =====")
    print("  ① 라벨은 원경로(청산룰 미적용) — 랭킹 검증용이지 실현손익 근거 아님.")
    print(
        "  ② 유효 표본은 거래일 수. 종목-일이 많아도 거래일이 적으면 t 를 믿지 말 것."
    )
    print(
        "  ③ snapshot_min 이 유의하면 관측 시각 편중이 다른 피처를 오염시켰을 수 있다."
    )
    print("  ④ 사전 등록된 피처만 본다 — 여기서 새 피처를 찾아 넣으면 과적합이다.")
    print("  ⑤ 통과해도 즉시 라이브 금지: Stage 2 shadow(현행 청산룰 리플레이) 선행.")


if __name__ == "__main__":
    asyncio.run(main())
