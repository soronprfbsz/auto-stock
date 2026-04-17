"""성과 분석 리포터

메트릭:
- 평균 수익률, 승률
- Sharpe (일별 수익률 근사), MDD
- Bucket 분석 (점수대별, 이벤트타입별, 연도별)
- KOSPI 벤치마크 대비
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd
import structlog

logger = structlog.get_logger()


def _summary_stats(trades: pd.DataFrame) -> dict:
    if trades.empty:
        return {"count": 0}
    rets = trades["return_pct"].astype(float)
    count = len(trades)
    avg = float(rets.mean())
    win_rate = float((rets > 0).sum() / count)
    std = float(rets.std(ddof=0)) if count > 1 else 0.0
    # 연환산 샤프 근사: 평균 보유 기간 기준
    avg_holding = float(trades["holding_days_actual"].mean()) if count else 1.0
    periods_per_year = 250 / max(avg_holding, 1.0)
    sharpe = (avg * periods_per_year) / (std * math.sqrt(periods_per_year)) if std > 0 else 0.0

    # MDD: 누적 수익 곡선 기준
    cum = (1 + rets).cumprod()
    peak = cum.cummax()
    dd = (cum - peak) / peak
    mdd = float(dd.min()) if not dd.empty else 0.0

    return {
        "count": count,
        "avg_return_pct": round(avg * 100, 2),
        "win_rate_pct": round(win_rate * 100, 1),
        "std_pct": round(std * 100, 2),
        "sharpe_approx": round(sharpe, 2),
        "mdd_pct": round(mdd * 100, 2),
        "avg_holding_days": round(avg_holding, 1),
        "max_return_pct": round(float(rets.max()) * 100, 2),
        "min_return_pct": round(float(rets.min()) * 100, 2),
    }


def _by_bucket(trades: pd.DataFrame, column: str, buckets: list[tuple[str, int, int]]) -> pd.DataFrame:
    """점수 버킷 분석: [(label, low, high_exclusive)]"""
    rows = []
    for label, lo, hi in buckets:
        mask = (trades[column] >= lo) & (trades[column] < hi)
        subset = trades[mask]
        stats = _summary_stats(subset)
        stats[column] = label
        rows.append(stats)
    return pd.DataFrame(rows)


def _by_group(trades: pd.DataFrame, column: str) -> pd.DataFrame:
    """그룹별 분석 (event_type, 연도 등)"""
    rows = []
    for val, subset in trades.groupby(column):
        stats = _summary_stats(subset)
        stats[column] = val
        rows.append(stats)
    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.sort_values("count", ascending=False)
    return df


def generate_report(trades: pd.DataFrame, output_dir: Path) -> dict:
    """백테스트 성과 리포트 생성

    Returns:
        요약 메트릭 dict
    """
    output_dir.mkdir(parents=True, exist_ok=True)

    if trades.empty:
        logger.warning("trades 빈 DataFrame — 리포트 생성 스킵")
        return {"count": 0}

    # 연도 추가
    trades = trades.copy()
    trades["entry_year"] = pd.to_datetime(trades["entry_date"]).dt.year.astype(int)

    # 전체 요약
    overall = _summary_stats(trades)

    # 점수 버킷
    score_buckets = [
        ("60-69", 60, 70),
        ("70-79", 70, 80),
        ("80-89", 80, 90),
        ("90-100", 90, 101),
    ]
    by_score = _by_bucket(trades, "proxy_score", score_buckets)

    # 이벤트 타입
    by_event = _by_group(trades, "event_type")

    # 연도별
    by_year = _by_group(trades, "entry_year")

    # 청산 사유
    by_exit = _by_group(trades, "exit_reason")

    # 저장
    trades.to_csv(output_dir / "trades.csv", index=False, encoding="utf-8-sig")
    by_score.to_csv(output_dir / "by_score_bucket.csv", index=False, encoding="utf-8-sig")
    by_event.to_csv(output_dir / "by_event_type.csv", index=False, encoding="utf-8-sig")
    by_year.to_csv(output_dir / "by_year.csv", index=False, encoding="utf-8-sig")
    by_exit.to_csv(output_dir / "by_exit_reason.csv", index=False, encoding="utf-8-sig")

    # 요약 출력
    print("\n" + "=" * 70)
    print("📊 Earnings Surprise Backtest Report")
    print("=" * 70)
    print(f"\n▶ 전체 성과 ({overall['count']}건)")
    for k, v in overall.items():
        if k != "count":
            print(f"   {k:25s}: {v}")

    print("\n▶ 점수 버킷별")
    if not by_score.empty:
        print(by_score.to_string(index=False))

    print("\n▶ 이벤트 타입별")
    if not by_event.empty:
        print(by_event.to_string(index=False))

    print("\n▶ 연도별")
    if not by_year.empty:
        print(by_year.to_string(index=False))

    print("\n▶ 청산 사유별")
    if not by_exit.empty:
        print(by_exit.to_string(index=False))

    print(f"\n📁 상세 CSV: {output_dir}")
    print("=" * 70 + "\n")

    return overall


def compare_to_benchmark(
    trades: pd.DataFrame,
    kospi_prices: pd.DataFrame,
) -> dict:
    """KOSPI 벤치마크 대비 알파 계산

    kospi_prices: [{date, close}, ...]
    """
    if trades.empty or kospi_prices.empty:
        return {"alpha_pct": None}

    kospi = kospi_prices.copy()
    kospi["date"] = pd.to_datetime(kospi["date"]).dt.date
    kospi = kospi.sort_values("date")

    # 각 진입~청산 기간 동안 KOSPI 수익률
    kospi_rets = []
    for rec in trades.to_dict("records"):
        ed = pd.to_datetime(rec["entry_date"]).date()
        xd = pd.to_datetime(rec["exit_date"]).date()
        sub = kospi[(kospi["date"] >= ed) & (kospi["date"] <= xd)]
        if len(sub) < 2:
            continue
        entry_k = float(sub.iloc[0]["close"])
        exit_k = float(sub.iloc[-1]["close"])
        kospi_rets.append((exit_k - entry_k) / entry_k)

    if not kospi_rets:
        return {"alpha_pct": None}

    strategy_avg = float(trades["return_pct"].mean())
    kospi_avg = float(np.mean(kospi_rets))
    alpha = strategy_avg - kospi_avg

    return {
        "strategy_avg_return_pct": round(strategy_avg * 100, 2),
        "kospi_avg_return_pct": round(kospi_avg * 100, 2),
        "alpha_pct": round(alpha * 100, 2),
        "alpha_win_rate": round(
            float(sum(1 for s, k in zip(trades["return_pct"], kospi_rets) if s > k) / len(kospi_rets) * 100), 1
        ),
    }
