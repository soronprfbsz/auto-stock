"""재무제표·주식총수·배당 백필 워커 (1회성, 멱등)."""

import asyncio

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.fundamental.repositories import FundamentalRepository
from app.external.dart.fundamentals import DartFundamentalsClient, FinStmtLine, compute_ratios, extract_figures

logger = structlog.get_logger()

REPRT_CODES = ["11011", "11012", "11013", "11014"]  # 사업/반기/1Q/3Q
_DEFAULT_LAG = {
    "11011": ("+1", "0401"),
    "11012": ("0", "0815"),
    "11013": ("0", "0515"),
    "11014": ("0", "1115"),
}


def _default_rcept_dt(bsns_year: str, reprt_code: str) -> str:
    """보수적 공시 지연 기본값(룩어헤드 안전측): 사업보고서=다음해 4/1, 반기=당해 8/15, 1Q=5/15, 3Q=11/15."""
    offset, mmdd = _DEFAULT_LAG[reprt_code]
    year = int(bsns_year) + (1 if offset == "+1" else 0)
    return f"{year}{mmdd}"


def _dedupe_lines(lines: list[FinStmtLine]) -> list[FinStmtLine]:
    """(sj_div, account_id) 중복 라인 제거, 최초 출현만 유지.

    DART 응답이 같은 계정을 중복 반환할 수 있는데, 그대로 넘기면
    upsert_statement_lines 의 unique 제약(uq_fin_stmt_line) 위반으로 flush 가 실패한다.
    """
    seen: set[tuple[str, str]] = set()
    deduped: list[FinStmtLine] = []
    for ln in lines:
        key = (ln.sj_div, ln.account_id)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(ln)
    return deduped


async def backfill_one(
    dart: DartFundamentalsClient,
    session: AsyncSession,
    stock_code: str,
    corp_code: str,
    bsns_year: str,
    reprt_code: str,
) -> bool:
    """한 (종목,연도,보고서) 처리. 라인이 존재해 정상 처리되면 True, 응답이 비어있으면 False."""
    lines, fs_div = await dart.fetch_statement_lines(corp_code, bsns_year, reprt_code)
    if not lines:
        return False
    lines = _dedupe_lines(lines)

    rcept_dt = _default_rcept_dt(bsns_year, reprt_code)
    shares = await dart.fetch_shares_outstanding(corp_code, bsns_year, reprt_code)
    figures = extract_figures(lines)
    ratios = compute_ratios(figures, shares)

    repo = FundamentalRepository(session)
    await repo.upsert_statement_lines(stock_code, corp_code, bsns_year, reprt_code, fs_div, "", rcept_dt, lines)
    await repo.upsert_fundamental_ratio(stock_code, bsns_year, reprt_code, fs_div, rcept_dt, figures, shares, ratios)
    if reprt_code == "11011":  # 배당은 사업보고서 기준 연 1회
        dividend = await dart.fetch_dividend(corp_code, bsns_year, reprt_code)
        await repo.upsert_dividend(stock_code, bsns_year, rcept_dt, dividend)
    return True


async def backfill_universe(
    dart: DartFundamentalsClient,
    session: AsyncSession,
    universe: list[dict],
    years: list[str],
    throttle_sec: float = 0.1,
) -> None:
    """유니버스 × 연도 × 보고서 전수 백필.

    (종목,연도,보고서) 단위마다 성공 시 커밋, 실패 시 롤백 후 경고 로그만 남기고 계속한다.
    롤백 없이 넘어가면 flush 실패로 세션 트랜잭션이 오염돼 이후 모든 종목이 연쇄 실패한다.
    """
    persisted = 0
    for entry in universe:
        for year in years:
            for reprt_code in REPRT_CODES:
                try:
                    ok = await backfill_one(dart, session, entry["stock_code"], entry["corp_code"], year, reprt_code)
                    await session.commit()
                    persisted += int(ok)
                except Exception as e:
                    await session.rollback()
                    logger.warning(
                        "재무 백필 실패",
                        stock_code=entry["stock_code"],
                        bsns_year=year,
                        reprt_code=reprt_code,
                        error=str(e),
                    )
                await asyncio.sleep(throttle_sec)  # DART 예의상 스로틀
        logger.info("재무 백필 진행", stock_code=entry["stock_code"], persisted=persisted)
    logger.info("재무 백필 완료", persisted=persisted, universe_size=len(universe))
