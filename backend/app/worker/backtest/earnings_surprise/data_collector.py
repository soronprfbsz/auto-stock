"""과거 공시 + 일봉 데이터 수집 → Parquet 저장

사용처: earnings_surprise 백테스트 사전 데이터 준비
"""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import structlog

from app.external.dart.client import DartClient
from app.external.dart.models import DartDisclosure
from app.worker.trading.strategy.swing.collector import EXCLUDE_KEYWORDS

logger = structlog.get_logger()


# 백테스트 전용 확장 키워드 — 정기공시(분기/반기/사업보고서) 포함
POSITIVE_KEYWORDS_BACKTEST = [
    # 정기공시 (실적 본문 포함)
    "분기보고서",
    "반기보고서",
    "사업보고서",
    # 잠정 실적
    "잠정",
    "영업(잠정)",
    "매출액또는손익구조",
    # 계약
    "수주",
    "공급계약",
    "납품계약",
    "신규계약",
    "계약체결",
    # 자사주
    "자기주식취득",
    "자기주식소각",
    # 승인/기술
    "양산",
    "승인",
    "인허가",
    "허가",
    "임상",
    "FDA",
    "특허",
    "독점",
]


def _is_positive(report_nm: str) -> bool:
    return any(k in report_nm for k in POSITIVE_KEYWORDS_BACKTEST) and not any(k in report_nm for k in EXCLUDE_KEYWORDS)


async def collect_disclosures(
    dart: DartClient,
    start_date: date,
    end_date: date,
    output_path: Path,
    chunk_days: int = 30,
) -> pd.DataFrame:
    """DART 공시 수집 → 긍정 공시만 필터링 → Parquet 저장

    DART API는 날짜 범위별로 chunk 단위로 페이징 조회.
    """
    all_rows: list[dict] = []
    cursor = start_date
    while cursor <= end_date:
        chunk_end = min(cursor + timedelta(days=chunk_days - 1), end_date)
        logger.info("DART 공시 수집 chunk", start=cursor.isoformat(), end=chunk_end.isoformat())
        # 주요사항 + 정기공시 각각 조회
        for pblntf_ty in ("B", "A"):
            try:
                items: list[DartDisclosure] = await dart.search_disclosures(
                    bgn_de=cursor.strftime("%Y%m%d"),
                    end_de=chunk_end.strftime("%Y%m%d"),
                    pblntf_ty=pblntf_ty,
                    page_count=100,
                )
            except Exception as e:
                logger.warning("DART 공시 조회 실패", error=str(e), start=cursor.isoformat())
                items = []
            for d in items:
                if not d.is_listed or not d.stock_code:
                    continue
                if not _is_positive(d.report_nm):
                    continue
                all_rows.append(
                    {
                        "rcept_no": d.rcept_no,
                        "corp_code": d.corp_code,
                        "stock_code": d.stock_code,
                        "corp_name": d.corp_name,
                        "corp_cls": d.corp_cls,
                        "report_nm": d.report_nm,
                        "rcept_dt": d.rcept_dt,
                        "pblntf_ty": pblntf_ty,
                    }
                )
        cursor = chunk_end + timedelta(days=1)

    df = pd.DataFrame(all_rows).drop_duplicates(subset=["rcept_no"])
    output_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(output_path, index=False, encoding="utf-8-sig")
    logger.info("DART 공시 수집 완료", rows=len(df), output=str(output_path))
    return df


def collect_daily_prices(
    stock_codes: set[str],
    start_date: date,
    end_date: date,
    output_path: Path,
) -> pd.DataFrame:
    """pykrx로 종목별 일봉 수집 → Parquet 저장

    pykrx는 KRX 공식 데이터를 무료/무제한으로 제공.
    일봉 시가/고가/저가/종가/거래량/거래대금 포함.
    """
    from pykrx import stock as krx

    bgn = start_date.strftime("%Y%m%d")
    end = end_date.strftime("%Y%m%d")

    rows: list[pd.DataFrame] = []
    total = len(stock_codes)
    for i, code in enumerate(sorted(stock_codes), 1):
        try:
            df = krx.get_market_ohlcv(bgn, end, code)
            if df is None or df.empty:
                continue
            df = df.reset_index().rename(
                columns={
                    "날짜": "date",
                    "시가": "open",
                    "고가": "high",
                    "저가": "low",
                    "종가": "close",
                    "거래량": "volume",
                    "거래대금": "trading_value",
                }
            )
            df["stock_code"] = code
            rows.append(df)
        except Exception as e:
            logger.warning("pykrx 일봉 조회 실패", code=code, error=str(e))
        if i % 50 == 0:
            logger.info("일봉 수집 진행", done=i, total=total)

    if not rows:
        logger.warning("일봉 수집 0건")
        return pd.DataFrame()

    combined = pd.concat(rows, ignore_index=True)
    combined["date"] = pd.to_datetime(combined["date"]).dt.date
    output_path.parent.mkdir(parents=True, exist_ok=True)
    combined.to_csv(output_path, index=False, encoding="utf-8-sig")
    logger.info("일봉 수집 완료", rows=len(combined), codes=combined["stock_code"].nunique(), output=str(output_path))
    return combined


async def fetch_disclosure_bodies(
    dart: DartClient,
    disclosures_df: pd.DataFrame,
    output_path: Path,
    concurrency: int = 1,
    max_retries: int = 3,
) -> pd.DataFrame:
    """공시 본문 수집 (Zip 다운로드 + XML 파싱)

    DART rate limit 매우 엄격 → concurrency=1 + 재시도 backoff로 안정화.
    """
    sem = asyncio.Semaphore(concurrency)

    async def _fetch_one(row: dict) -> dict:
        async with sem:
            # 순차 호출 + 실패 시 지수 backoff
            for attempt in range(max_retries + 1):
                try:
                    body = await dart.get_disclosure_summary(
                        rcept_no=row["rcept_no"],
                        report_nm=row["report_nm"],
                        rcept_dt=row["rcept_dt"],
                    )
                    if body:
                        return {"rcept_no": row["rcept_no"], "body_text": body[:8000]}
                    # 빈 본문도 재시도 대상
                except Exception as e:
                    if attempt == max_retries:
                        logger.warning(
                            "공시 본문 조회 최종 실패",
                            rcept_no=row["rcept_no"],
                            error=str(e),
                            attempts=attempt + 1,
                        )
                if attempt < max_retries:
                    await asyncio.sleep(0.5 * (2**attempt))  # 0.5s → 1s → 2s
            return {"rcept_no": row["rcept_no"], "body_text": ""}

    rows = disclosures_df.to_dict("records")
    total = len(rows)
    results: list[dict] = []
    batch_size = 100
    for i in range(0, total, batch_size):
        batch = rows[i : i + batch_size]
        batch_results = await asyncio.gather(*(_fetch_one(r) for r in batch))
        results.extend(batch_results)
        logger.info("공시 본문 수집 진행", done=min(i + batch_size, total), total=total)

    body_df = pd.DataFrame(results)
    merged = disclosures_df.merge(body_df, on="rcept_no", how="left")
    merged["body_text"] = merged["body_text"].fillna("")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    merged.to_csv(output_path, index=False, encoding="utf-8-sig")
    logger.info("공시 본문 수집 완료", rows=len(merged), output=str(output_path))
    return merged
