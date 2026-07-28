"""DART 공시 이벤트 드리프트 백테스트 (신규 후보 검증 — docs/strategy-research.md).

가설(2026-07-21 외부 리서치): 한국은 개인의 콘트라리안 매매가 과소반응을 만들어
하드 이벤트 공시(공급계약·무상증자·자사주취득 등) 이후 수일~수주 드리프트가 존재
(한국 PEAD 계열). 개인 실행 속도(공시 익일 시가 진입)로도 잡히는지 이벤트 스터디로 검증.

방법: DART list.json 2년 스윕(월 단위, pblntf_ty B/I) → report_nm 정규식으로 하드 이벤트
분류 → 익일 시가 진입, +1/3/5/10/20 거래일 종가 청산의 raw/시장조정(abnormal) 수익률.
시장조정 = 동일 구간 KOSPI/KOSDAQ(corp_cls 매칭, market_index_daily) 수익률 차감.

이벤트 유형:
  [롱 후보]   supply(단일판매·공급계약체결) / free_issue(무상증자결정) /
              buyback(자기주식취득·신탁계약체결)
  [회피 참조] rights_issue(유상증자결정) / cb_bw(전환·신주인수권부·교환사채 발행결정)
  [무부호]    earn_shock(매출액또는손익구조 변동 — 제목만으론 방향 불명, 참조용)

한계: ①[기재정정] 등 대괄호 prefix 재공시 제외(원공시만) — 접수시각 미반영이라 장중
공시도 익일 시가 진입(보수적, 당일 종가 반응은 놓침). ②상장폐지 종목은 KIS 일봉이
안 나와 탈락 → 생존편향(특히 악재 유형의 abnormal이 실제보다 후하게 나올 수 있음).
③유동성 게이트(평균 거래대금 10억·주가 1000원↑)로 실행가능 유니버스 근사.
④in-sample 단일 패스(임계 탐색 없음) — 그래도 도입 전 forward 검증 필수.

실행(auto-stock-api 컨테이너, DART_API_KEY env 필요):
    docker cp shadow_dart_drift.py auto-stock-api:/app/sdd.py
    docker exec -w /app auto-stock-api python sdd.py
옵션: --start/--end YYYYMMDD(이벤트 수집 범위), --cache /app/sdd_cache.json,
      --cap-per-type N(기본 700, 초과 시 날짜 균등 다운샘플·로그 명시)
"""

from __future__ import annotations

import argparse
import asyncio
import bisect
import json
import math
import os
import re
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta

if "/app" not in sys.path:
    sys.path.insert(0, "/app")

ROUND_TRIP_COST = 0.0033
HORIZONS = (1, 3, 5, 10, 20)
MIN_AVG_TV = 1_000_000_000  # 평균 거래대금 10억 미만 제외(슬리피지 비현실)
MIN_OPEN_PRICE = 1000

# report_nm(공백 strip) 분류. 대괄호 prefix([기재정정] 등)는 사전 제외.
TYPE_PATTERNS = [
    ("supply", re.compile(r"단일판매|공급계약체결"), None),
    ("free_issue", re.compile(r"무상증자결정"), re.compile(r"유무상")),
    ("buyback", re.compile(r"자기주식취득"), re.compile(r"해지")),
    ("rights_issue", re.compile(r"유상증자결정"), re.compile(r"유무상")),
    (
        "cb_bw",
        re.compile(r"전환사채권발행결정|신주인수권부사채권발행결정|교환사채권발행결정"),
        None,
    ),
    ("earn_shock", re.compile(r"매출액또는손익구조"), None),
]
LONG_TYPES = ("supply", "free_issue", "buyback")
AVOID_TYPES = ("rights_issue", "cb_bw")


@dataclass
class Event:
    stock_code: str
    corp_cls: str  # Y=KOSPI K=KOSDAQ
    rcept_dt: str  # YYYYMMDD
    etype: str
    report_nm: str


def classify(report_nm: str) -> str | None:
    name = report_nm.strip()
    if name.startswith("["):  # 정정/첨부추가 재공시 — 원공시만 집계
        return None
    for etype, pat, neg in TYPE_PATTERNS:
        if pat.search(name) and not (neg and neg.search(name)):
            return etype
    return None


# ---------------------------------------------------------------- DART sweep


async def sweep_dart(client, api_key, start, end):
    """월 단위 list.json 스윕 → 분류된 Event 리스트."""
    events, seen = [], set()
    scanned = 0
    cur = datetime.strptime(start, "%Y%m%d")
    end_dt = datetime.strptime(end, "%Y%m%d")
    while cur <= end_dt:
        month_end = min(
            (cur.replace(day=1) + timedelta(days=32)).replace(day=1)
            - timedelta(days=1),
            end_dt,
        )
        for ty in ("B", "I"):
            page = 1
            while True:
                r = await client.get(
                    "https://opendart.fss.or.kr/api/list.json",
                    params={
                        "crtfc_key": api_key,
                        "bgn_de": cur.strftime("%Y%m%d"),
                        "end_de": month_end.strftime("%Y%m%d"),
                        "pblntf_ty": ty,
                        "page_count": 100,
                        "page_no": page,
                    },
                )
                d = r.json()
                status = d.get("status")
                if status == "013":  # 데이터 없음
                    break
                if status != "000":
                    print(
                        f"# DART 오류 status={status} {d.get('message')}",
                        file=sys.stderr,
                    )
                    return events, scanned
                for it in d.get("list", []):
                    scanned += 1
                    code = (it.get("stock_code") or "").strip()
                    cls = it.get("corp_cls")
                    if len(code) != 6 or cls not in ("Y", "K"):
                        continue
                    etype = classify(it.get("report_nm", ""))
                    if not etype:
                        continue
                    key = (code, etype, it["rcept_dt"])
                    if key in seen:
                        continue
                    seen.add(key)
                    events.append(
                        Event(code, cls, it["rcept_dt"], etype, it["report_nm"].strip())
                    )
                if page >= int(d.get("total_page", 1)):
                    break
                page += 1
                await asyncio.sleep(0.06)
            await asyncio.sleep(0.06)
        cur = month_end + timedelta(days=1)
    return events, scanned


def dedup_cluster(events, window_days=10):
    """같은 (종목,유형) 이벤트가 window 내 반복되면 첫 건만(클러스터 억제)."""
    out = []
    last: dict[tuple, datetime] = {}
    for ev in sorted(events, key=lambda e: (e.etype, e.stock_code, e.rcept_dt)):
        k = (ev.stock_code, ev.etype)
        dt = datetime.strptime(ev.rcept_dt, "%Y%m%d")
        if k in last and (dt - last[k]).days <= window_days:
            continue
        last[k] = dt
        out.append(ev)
    return out


def cap_per_type(events, cap):
    """유형별 cap 초과 시 날짜순 균등 다운샘플(결정적). 드롭 수를 로그."""
    by_type = defaultdict(list)
    for ev in events:
        by_type[ev.etype].append(ev)
    out = []
    for etype, evs in by_type.items():
        evs.sort(key=lambda e: (e.rcept_dt, e.stock_code))
        if len(evs) <= cap:
            out.extend(evs)
        else:
            step = len(evs) / cap
            picked = [evs[int(i * step)] for i in range(cap)]
            print(f"# cap: {etype} {len(evs)}→{cap} (날짜 균등 다운샘플)")
            out.extend(picked)
    return out


# ------------------------------------------------------------- price loading


def _merge_ranges(ranges, join_gap=10):
    ranges = sorted(ranges)
    merged = [list(ranges[0])]
    for s, e in ranges[1:]:
        if datetime.strptime(s, "%Y%m%d") <= datetime.strptime(
            merged[-1][1], "%Y%m%d"
        ) + timedelta(days=join_gap):
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    return merged


def _covered(cache_entry, s, e):
    return any(rs <= s and re_ >= e for rs, re_ in cache_entry.get("ranges", []))


async def fetch_event_bars(kis, events, cache_path):
    """이벤트별 [D-70, D+45] 윈도우를 종목 단위로 병합해 KIS 일봉 fetch(+JSON 캐시)."""
    cache = {}
    if os.path.exists(cache_path):
        with open(cache_path) as f:
            cache = json.load(f)
    need = defaultdict(list)
    for ev in events:
        d = datetime.strptime(ev.rcept_dt, "%Y%m%d")
        need[ev.stock_code].append(
            (
                (d - timedelta(days=70)).strftime("%Y%m%d"),
                (d + timedelta(days=45)).strftime("%Y%m%d"),
            )
        )
    n_fetch = 0
    for i, (code, ranges) in enumerate(sorted(need.items())):
        entry = cache.setdefault(code, {"ranges": [], "bars": {}})
        for s, e in _merge_ranges(ranges):
            if _covered(entry, s, e):
                continue
            try:
                daily = await kis.get_daily_price_range(
                    code, start_date=s, end_date=e, period="D"
                )
                for c in daily:
                    if c.close_price > 0:
                        entry["bars"][c.date] = [
                            c.open_price,
                            c.high_price,
                            c.low_price,
                            c.close_price,
                            c.volume,
                        ]
            except Exception as ex:
                print(f"# fetch 실패 {code} {s}~{e}: {ex}", file=sys.stderr)
            entry["ranges"] = _merge_ranges(entry["ranges"] + [[s, e]], join_gap=0)
            n_fetch += 1
            await asyncio.sleep(0.12)
        if n_fetch and n_fetch % 200 == 0:
            with open(cache_path, "w") as f:
                json.dump(cache, f)
            print(f"# 진행 {i}/{len(need)} 종목, fetch {n_fetch}회")
    with open(cache_path, "w") as f:
        json.dump(cache, f)
    print(f"# 일봉 fetch 완료: 종목 {len(need)}개, API 호출 {n_fetch}회")
    return cache


async def load_index_ohlc():
    """market_index_daily → {index_code: (sorted_dates, {date:(open,close)})}."""
    from sqlalchemy import select

    from app.common.database import async_session_factory
    from app.domains.market_index.models import MarketIndexDaily

    out = {}
    async with async_session_factory() as db:
        for idx in ("KOSPI", "KOSDAQ"):
            rows = (
                await db.execute(
                    select(
                        MarketIndexDaily.trade_date,
                        MarketIndexDaily.open_price,
                        MarketIndexDaily.close_price,
                    )
                    .where(MarketIndexDaily.index_code == idx)
                    .order_by(MarketIndexDaily.trade_date)
                )
            ).all()
            m, dates = {}, []
            for d, o, c in rows:
                ds = d.strftime("%Y%m%d")
                dates.append(ds)
                m[ds] = (float(o or 0), float(c or 0))
            out[idx] = (dates, m)
    return out


# ------------------------------------------------------------------ analysis


@dataclass
class Outcome:
    etype: str
    corp_cls: str
    rcept_dt: str
    stock_code: str
    raw: dict  # h -> raw ret
    abn: dict  # h -> abnormal ret (None 가능)


def index_ret(idx_data, cls, d_entry, d_exit):
    dates, m = idx_data["KOSPI" if cls == "Y" else "KOSDAQ"]
    if d_entry not in m or d_exit not in m:
        return None
    o = m[d_entry][0]
    if o <= 0:  # open 미적재 시 전일 종가 폴백
        i = bisect.bisect_left(dates, d_entry) - 1
        if i < 0:
            return None
        o = m[dates[i]][1]
    c = m[d_exit][1]
    return (c - o) / o if o > 0 else None


def _entry_point(ev, cache):
    """이벤트의 진입점(익일 시가) + 게이트 판정. 반환 ((dates,bars,t0,open0), None) 또는 (None, 사유)."""
    entry = cache.get(ev.stock_code)
    if not entry or not entry["bars"]:
        return None, "no_bars"
    dates = sorted(entry["bars"].keys())
    t0 = bisect.bisect_right(dates, ev.rcept_dt)
    if t0 >= len(dates):
        return None, "too_recent"
    if t0 < 10:
        return None, "short_history"
    bars = entry["bars"]
    open0 = bars[dates[t0]][0]
    if open0 < MIN_OPEN_PRICE:
        return None, "low_price"
    win = dates[max(0, t0 - 20) : t0]
    avg_tv = sum(bars[d][3] * bars[d][4] for d in win) / len(win)
    if avg_tv < MIN_AVG_TV:
        return None, "illiquid"
    return (dates, bars, t0, open0), None


def compute_outcomes(events, cache, idx_data):
    outcomes, drops = [], defaultdict(int)
    for ev in events:
        pt, reason = _entry_point(ev, cache)
        if pt is None:
            drops[reason] += 1
            continue
        dates, bars, t0, open0 = pt
        raw, abn = {}, {}
        for h in HORIZONS:
            ei = t0 + h - 1
            if ei >= len(dates):
                continue
            r = (bars[dates[ei]][3] - open0) / open0
            raw[h] = r
            ir = index_ret(idx_data, ev.corp_cls, dates[t0], dates[ei])
            abn[h] = (r - ir) if ir is not None else None
        if raw:
            outcomes.append(
                Outcome(ev.etype, ev.corp_cls, ev.rcept_dt, ev.stock_code, raw, abn)
            )
        else:
            drops["too_recent"] += 1
    return outcomes, drops


def _stats(xs):
    n = len(xs)
    if n == 0:
        return None
    mean = sum(xs) / n
    var = sum((x - mean) ** 2 for x in xs) / max(n - 1, 1)
    se = math.sqrt(var / n) if n > 1 else float("inf")
    s = sorted(xs)
    med = s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2
    return {
        "n": n,
        "mean": mean,
        "med": med,
        "win": sum(1 for x in xs if x > 0) / n * 100,
        "t": mean / se if se > 0 else 0.0,
    }


def halfyear(d):
    y, m = d[:4], int(d[4:6])
    return f"{y}H{1 if m <= 6 else 2}"


def report(outcomes):
    by_type = defaultdict(list)
    for o in outcomes:
        by_type[o.etype].append(o)
    for etype in list(LONG_TYPES) + list(AVOID_TYPES) + ["earn_shock"]:
        evs = by_type.get(etype)
        if not evs:
            continue
        tag = (
            "롱후보"
            if etype in LONG_TYPES
            else ("회피참조" if etype in AVOID_TYPES else "무부호참조")
        )
        print(f"\n===== [{etype}] ({tag}) N={len(evs)} =====")
        print(
            f"{'h':>3} {'n':>5} {'raw%':>8} {'net%':>8} {'abn%':>8} {'abn중앙%':>9} {'abn승%':>7} {'t(abn)':>7}"
        )
        for h in HORIZONS:
            raws = [o.raw[h] for o in evs if h in o.raw]
            abns = [o.abn[h] for o in evs if o.abn.get(h) is not None]
            rs, as_ = _stats(raws), _stats(abns)
            if not rs:
                continue
            print(
                f"{h:>3} {rs['n']:>5} {rs['mean'] * 100:>+8.3f} {(rs['mean'] - ROUND_TRIP_COST) * 100:>+8.3f} "
                f"{(as_['mean'] * 100 if as_ else float('nan')):>+8.3f} "
                f"{(as_['med'] * 100 if as_ else float('nan')):>+9.3f} "
                f"{(as_['win'] if as_ else float('nan')):>7.1f} "
                f"{(as_['t'] if as_ else float('nan')):>7.2f}"
            )
        # h=5 안정성 분해
        h = 5
        pairs = [(o, o.abn.get(h)) for o in evs if o.abn.get(h) is not None]
        if len(pairs) >= 10:
            for label, keyf in (
                ("시장", lambda o: "KOSPI" if o.corp_cls == "Y" else "KOSDAQ"),
                ("반기", lambda o: halfyear(o.rcept_dt)),
            ):
                groups = defaultdict(list)
                for o, a in pairs:
                    groups[keyf(o)].append(a)
                cells = []
                for g in sorted(groups):
                    st = _stats(groups[g])
                    cells.append(
                        f"{g} n={st['n']} abn{st['mean'] * 100:+.2f}% 승{st['win']:.0f}%"
                    )
                print(f"  [h=5 {label}별] " + " | ".join(cells))
            top_removed = sorted((a for _, a in pairs), reverse=True)[3:]
            st = _stats(top_removed)
            print(
                f"  [h=5 상위3승자 제거] abn평균 {st['mean'] * 100:+.3f}% (전체 {_stats([a for _, a in pairs])['mean'] * 100:+.3f}%)"
            )


PATH_HORIZONS = (5, 10, 20)
PATH_SL_LEVELS = (-0.05, -0.10)
TP_LEVELS = (0.05, 0.06, 0.08, 0.10, 0.12, 0.15, 0.20)
TRAIL_GIVEBACKS = (0.03, 0.05, 0.07)
TRAIL_ACTIVATE = 0.05
MFE_MARKS = (0.05, 0.08, 0.10, 0.12, 0.15, 0.20)


def path_report(events, cache, etype):
    """보유 중 경로 분석: MDD 분포 + 고정보유 vs 손절 병행 비교 (raw·비용차감 net 기준).

    SL 체결 모델: 당일 시가가 이미 SL 이하(갭 관통)면 시가 체결, 아니면 장중 저가가
    SL 터치 시 SL 가격 체결(보수: 진입일 포함 매일 검사). 시장조정 없음(SL은 raw 가격 동작).
    """
    pts = []
    for ev in events:
        if ev.etype != etype:
            continue
        pt, _ = _entry_point(ev, cache)
        if pt:
            pts.append((ev, *pt))
    print(
        f"\n===== [{etype}] 보유경로 분석 N={len(pts)} (raw−비용 {ROUND_TRIP_COST:.2%}) ====="
    )
    for H in PATH_HORIZONS:
        rows = []
        for ev, dates, bars, t0, open0 in pts:
            end = t0 + H - 1
            if end >= len(dates):
                continue
            seq = [bars[dates[j]] for j in range(t0, end + 1)]
            mdd = min(b[2] for b in seq) / open0 - 1
            res = {"ev": ev, "mdd": mdd, "none": seq[-1][3] / open0 - 1}
            for sl in PATH_SL_LEVELS:
                ret = res["none"]
                for b in seq:
                    if b[0] / open0 - 1 <= sl:  # 갭 관통 → 시가 체결
                        ret = b[0] / open0 - 1
                        break
                    if b[2] / open0 - 1 <= sl:  # 장중 터치 → SL가 체결
                        ret = sl
                        break
                res[f"sl{int(sl * 100)}"] = ret
            rows.append(res)
        if not rows:
            continue
        mdds = sorted(r["mdd"] for r in rows)

        def pct(q):
            return mdds[min(int(len(mdds) * q), len(mdds) - 1)]

        touch = {sl: sum(1 for r in rows if r["mdd"] <= sl) for sl in PATH_SL_LEVELS}
        print(
            f"\n[H={H}] n={len(rows)} | 보유중 MDD(저가): p10 {pct(0.10) * 100:+.1f}% p25 {pct(0.25) * 100:+.1f}% "
            f"중앙 {pct(0.5) * 100:+.1f}% p75 {pct(0.75) * 100:+.1f}% p90 {pct(0.90) * 100:+.1f}% | "
            f"-5%터치 {touch[-0.05]}건({touch[-0.05] / len(rows) * 100:.0f}%) -10%터치 {touch[-0.10]}건({touch[-0.10] / len(rows) * 100:.0f}%)"
        )
        for key, label in (
            ("none", "고정보유(SL없음)"),
            ("sl-5", "SL -5%"),
            ("sl-10", "SL -10%"),
        ):
            nets = [r[key] - ROUND_TRIP_COST for r in rows]
            st = _stats(nets)
            line = (
                f"  {label:<14} net avg {st['mean'] * 100:+.3f}% 중앙 {st['med'] * 100:+.3f}% "
                f"승 {st['win']:.1f}% 합 {sum(nets) * 100:+.1f}%p"
            )
            if key != "none":
                hits = [r for r in rows if r[key] != r["none"]]
                if hits:
                    delta = sum(r[key] - r["none"] for r in hits) / len(hits)
                    line += (
                        f" | 발동 {len(hits)}건, 발동건 Δ(SL−보유) {delta * 100:+.2f}%p"
                    )
                else:
                    line += " | 발동 0건"
            print(line)
    # 개별 이벤트 상하위 (H=5 기준)
    fin = []
    for ev, dates, bars, t0, open0 in pts:
        end = t0 + 4
        if end < len(dates):
            fin.append((bars[dates[end]][3] / open0 - 1, ev))
    fin.sort(reverse=True)
    fmt = lambda x: f"{x[1].stock_code}({x[1].rcept_dt}) {x[0] * 100:+.1f}%"
    print(f"\n  [H=5 상위5] {' | '.join(fmt(x) for x in fin[:5])}")
    print(f"  [H=5 하위5] {' | '.join(fmt(x) for x in fin[-5:])}")


def _simulate(seq, open0, tp=None, sl=None, trail=None):
    """진입일~만기일 일봉을 걸으며 청산 정책을 적용. 반환 (수익률, 사유, 보유일수).

    체결 모델: ①시가 갭 판정 우선(갭이 임계를 관통하면 시가 체결) ②장중은 SL 우선
    (일봉으론 고·저가 순서를 모르므로 보수적) ③트레일링 peak 은 **종가 기준**으로
    갱신(일중 고점 추적 불가 — 실제 5분 폴링보다 보수적) ④미터치 시 만기 종가.
    """
    peak = None
    for i, b in enumerate(seq):
        o, hi, lo, c = b[0], b[1], b[2], b[3]
        o_r = o / open0 - 1
        if sl is not None and o_r <= sl:
            return o_r, "sl_gap", i
        if tp is not None and o_r >= tp:
            return o_r, "tp_gap", i
        if trail is not None and peak is not None:
            act, give = trail
            if peak >= act and o_r <= peak - give:
                return o_r, "trail_gap", i
        if sl is not None and lo / open0 - 1 <= sl:
            return sl, "sl", i
        if tp is not None and hi / open0 - 1 >= tp:
            return tp, "tp", i
        if trail is not None and peak is not None:
            act, give = trail
            if peak >= act and lo / open0 - 1 <= peak - give:
                return peak - give, "trail", i
        c_r = c / open0 - 1
        if peak is None or c_r > peak:
            peak = c_r
    return seq[-1][3] / open0 - 1, "maturity", len(seq) - 1


def _paired(nets, base_nets):
    """페어드 차이(정책−고정보유)의 평균·t·개선건수."""
    diffs = [a - b for a, b in zip(nets, base_nets)]
    st = _stats(diffs)
    changed = sum(1 for d in diffs if abs(d) > 1e-9)
    return st, changed


def tp_report(events, cache, etype, base_sl=-0.10):
    """익절(TP)·트레일링 반사실: 고정보유 대비 net 개선 여부 + MFE(미실현 최대이익) 분포.

    "평균 기대수익보다 높이 떠 있을 때 익절하는 게 나은가"에 답하는 섹션.
    베이스라인 = 라이브 운영 형태(고정보유 + 재난 SL -10%).
    """
    pts = []
    for ev in events:
        if ev.etype != etype:
            continue
        pt, _ = _entry_point(ev, cache)
        if pt:
            pts.append((ev, *pt))
    print(
        f"\n===== [{etype}] 익절정책 반사실 N={len(pts)} "
        f"(raw−비용 {ROUND_TRIP_COST:.2%}, 베이스=고정보유+SL{base_sl:.0%}) ====="
    )
    for H in PATH_HORIZONS:
        rows = []
        for ev, dates, bars, t0, open0 in pts:
            end = t0 + H - 1
            if end >= len(dates):
                continue
            seq = [bars[dates[j]] for j in range(t0, end + 1)]
            mfe = max(b[1] for b in seq) / open0 - 1
            rows.append({"ev": ev, "seq": seq, "open0": open0, "mfe": mfe})
        if not rows:
            continue
        n = len(rows)
        mfes = sorted(r["mfe"] for r in rows)

        def q(p):
            return mfes[min(int(n * p), n - 1)]

        print(
            f"\n[H={H}] n={n} | 보유중 MFE(고가): p10 {q(0.10) * 100:+.1f}% p25 {q(0.25) * 100:+.1f}% "
            f"중앙 {q(0.5) * 100:+.1f}% p75 {q(0.75) * 100:+.1f}% p90 {q(0.90) * 100:+.1f}%"
        )
        # MFE 도달 건이 만기까지 얼마나 반납하는가 — 익절 논거의 핵심 통계
        cells = []
        for mark in MFE_MARKS:
            hit = [r for r in rows if r["mfe"] >= mark]
            if not hit:
                continue
            fins = [r["seq"][-1][3] / r["open0"] - 1 for r in hit]
            keep = sum(1 for f in fins if f >= mark) / len(hit) * 100
            cells.append(
                f"+{mark * 100:.0f}%도달 {len(hit)}건({len(hit) / n * 100:.0f}%)→만기평균 "
                f"{sum(fins) / len(fins) * 100:+.1f}% 유지율{keep:.0f}%"
            )
        for c in cells:
            print(f"    {c}")

        base = [
            _simulate(r["seq"], r["open0"], sl=base_sl)[0] - ROUND_TRIP_COST
            for r in rows
        ]
        bst = _stats(base)
        print(
            f"  {'고정보유(베이스)':<20} net avg {bst['mean'] * 100:+.3f}% 중앙 {bst['med'] * 100:+.3f}% "
            f"승 {bst['win']:.1f}% 합 {sum(base) * 100:+.1f}%p"
        )
        policies = [(f"TP +{tp * 100:.0f}%", {"tp": tp}) for tp in TP_LEVELS] + [
            (
                f"트레일 -{g * 100:.0f}%p(발동+{TRAIL_ACTIVATE * 100:.0f}%)",
                {"trail": (TRAIL_ACTIVATE, g)},
            )
            for g in TRAIL_GIVEBACKS
        ]
        for label, kw in policies:
            sims = [_simulate(r["seq"], r["open0"], sl=base_sl, **kw) for r in rows]
            nets = [s[0] - ROUND_TRIP_COST for s in sims]
            st = _stats(nets)
            dst, changed = _paired(nets, base)
            fired = sum(1 for s in sims if s[1].startswith(("tp", "trail")))
            hold = sum(s[2] + 1 for s in sims) / n
            print(
                f"  {label:<20} net avg {st['mean'] * 100:+.3f}% 중앙 {st['med'] * 100:+.3f}% "
                f"승 {st['win']:.1f}% 합 {sum(nets) * 100:+.1f}%p | 발동 {fired}건 "
                f"평균보유 {hold:.1f}일 | Δ {dst['mean'] * 100:+.3f}%p (t={dst['t']:+.2f}, 변동 {changed}건)"
            )
    # 반기별 안정성 — H=5 기준, 주요 TP 후보만
    H = 5
    rows = []
    for ev, dates, bars, t0, open0 in pts:
        end = t0 + H - 1
        if end >= len(dates):
            continue
        rows.append(
            {
                "ev": ev,
                "seq": [bars[dates[j]] for j in range(t0, end + 1)],
                "open0": open0,
            }
        )
    if rows:
        print(f"\n  [H={H} 반기별 안정성] (net avg)")
        groups = defaultdict(list)
        for r in rows:
            groups[halfyear(r["ev"].rcept_dt)].append(r)
        header = (
            ["고정보유"]
            + [f"TP+{int(tp * 100)}%" for tp in (0.08, 0.10, 0.12)]
            + ["트레일-5%p"]
        )
        print(
            "    "
            + "반기".ljust(8)
            + "n".rjust(4)
            + "".join(h.rjust(11) for h in header)
        )
        for g in sorted(groups):
            rs = groups[g]
            vals = [
                [
                    _simulate(r["seq"], r["open0"], sl=base_sl)[0] - ROUND_TRIP_COST
                    for r in rs
                ]
            ]
            for tp in (0.08, 0.10, 0.12):
                vals.append(
                    [
                        _simulate(r["seq"], r["open0"], sl=base_sl, tp=tp)[0]
                        - ROUND_TRIP_COST
                        for r in rs
                    ]
                )
            vals.append(
                [
                    _simulate(
                        r["seq"], r["open0"], sl=base_sl, trail=(TRAIL_ACTIVATE, 0.05)
                    )[0]
                    - ROUND_TRIP_COST
                    for r in rs
                ]
            )
            cells = "".join(f"{sum(v) / len(v) * 100:+10.2f}%" for v in vals)
            print("    " + g.ljust(8) + str(len(rs)).rjust(4) + cells)
    print(
        "\n  # 편향 주의: TP/트레일 체결은 일봉 고가·저가 터치=체결 가정(라이브 5분 폴링은"
        " 스파이크를 놓칠 수 있어 낙관), 고정보유 만기청산은 종가라 정확 → 비교는 TP에 유리하게 기움."
    )


async def main():
    import logging

    import app.bootstrap  # noqa: F401
    import httpx
    import structlog

    structlog.configure(
        wrapper_class=structlog.make_filtering_bound_logger(logging.WARNING)
    )
    p = argparse.ArgumentParser()
    p.add_argument("--start", default=None)
    p.add_argument("--end", default=None)
    p.add_argument("--cache", default="/app/sdd_cache.json")
    p.add_argument("--events-cache", default="/app/sdd_events.json")
    p.add_argument("--cap-per-type", type=int, default=700)
    p.add_argument(
        "--path-type", default=None, help="보유경로 분석할 이벤트 유형 (예: free_issue)"
    )
    p.add_argument(
        "--tp-type",
        default=None,
        help="익절정책 반사실을 돌릴 이벤트 유형 (예: free_issue)",
    )
    p.add_argument(
        "--only-type",
        default=None,
        help="이 유형만 남겨 일봉 fetch·분석 (속도 — 단일 유형 재분석용)",
    )
    args = p.parse_args()
    end = args.end or datetime.now().strftime("%Y%m%d")
    start = args.start or (
        datetime.strptime(end, "%Y%m%d") - timedelta(days=715)
    ).strftime("%Y%m%d")
    api_key = os.environ["DART_API_KEY"]

    print(
        f"# DART 이벤트 드리프트 백테스트 이벤트기간={start}~{end} 비용={ROUND_TRIP_COST}"
    )
    ev_cache = None
    if os.path.exists(args.events_cache):
        with open(args.events_cache) as f:
            ev_cache = json.load(f)
        if ev_cache.get("start") != start or ev_cache.get("end") != end:
            ev_cache = None  # 기간 불일치 → 재스윕
    if ev_cache:
        events = [Event(**e) for e in ev_cache["events"]]
        print(f"# 이벤트 캐시 로드 {len(events)}건 ({args.events_cache})")
    else:
        async with httpx.AsyncClient(timeout=30) as client:
            events, scanned = await sweep_dart(client, api_key, start, end)
        print(f"# 스캔 {scanned}건 → 분류 매치 {len(events)}건")
        events = dedup_cluster(events)
        print(f"# 클러스터 dedup(10일) 후 {len(events)}건")
        with open(args.events_cache, "w") as f:
            json.dump(
                {"start": start, "end": end, "events": [e.__dict__ for e in events]}, f
            )
    from collections import Counter

    print("# 유형별:", dict(Counter(e.etype for e in events)))
    if args.only_type:
        events = [e for e in events if e.etype == args.only_type]
        print(f"# --only-type {args.only_type} → {len(events)}건만 분석")
    events = cap_per_type(events, args.cap_per_type)

    from redis.asyncio import from_url

    from app.external.kis.auth import KisAuth
    from app.external.kis.domestic_stock import KisDomesticStock
    from app.external.kis.rest_client import KisRestClient

    redis_client = from_url(
        os.getenv("REDIS_URL", "redis://auto-stock-redis:6379/0"), decode_responses=True
    )
    kis = KisDomesticStock(
        KisRestClient(KisAuth(redis_client=redis_client, mode="real"))
    )
    cache = await fetch_event_bars(kis, events, args.cache)
    idx_data = await load_index_ohlc()

    outcomes, drops = compute_outcomes(events, cache, idx_data)
    print(f"# 결과 산출 {len(outcomes)}건, 탈락 {dict(drops)}")
    report(outcomes)
    if args.path_type:
        path_report(events, cache, args.path_type)
    if args.tp_type:
        tp_report(events, cache, args.tp_type)
    print(
        "\n# 해석 가이드: 롱후보는 abn>0·t>2·net>0 이 3중 충족돼야 후보 유지. "
        "회피참조(유증/CB)는 abn<0 확인 시 기존 전략 진입 게이트(최근 공시 종목 회피) 근거. "
        "생존편향(상폐 탈락)·접수시각 미반영(익일 시가 진입)·in-sample 유의."
    )


if __name__ == "__main__":
    asyncio.run(main())
