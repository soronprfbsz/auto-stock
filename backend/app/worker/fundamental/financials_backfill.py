"""재무제표·주식총수·배당 백필 워커 (1회성, 멱등)."""

import asyncio

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.fundamental.repositories import FundamentalRepository
from app.external.dart.fundamentals import (
    DartFundamentalsClient,
    DartQuotaExceededError,
    FinStmtLine,
    compute_ratios,
    extract_figures,
)
from app.external.dart.rate_limit import DartCircuitOpenError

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


def _resolve_filing(lines: list[FinStmtLine], stock_code: str, bsns_year: str, reprt_code: str) -> tuple[str, str]:
    """(rcept_no, rcept_dt). 응답의 실제 접수번호/접수일을 쓰되 보수적 기본값을 하한으로 둔다.

    rcept_no 앞 8자리가 실제 접수일(YYYYMMDD)이다. max() 로 기본값을 바닥에 깔면
    지연 공시(4/1 이후 접수)는 실제 접수일을 반영해 룩어헤드를 제거하고,
    재정정 공시로 접수일이 앞당겨지는 경우에도 안전측을 유지한다.
    """
    default_dt = _default_rcept_dt(bsns_year, reprt_code)
    rcept_no = next((ln.rcept_no for ln in lines if ln.rcept_no), "")
    if not rcept_no:
        logger.debug(
            "rcept_no 없음 — 보수적 기본 공시일 사용",
            stock_code=stock_code,
            bsns_year=bsns_year,
            reprt_code=reprt_code,
            rcept_dt=default_dt,
        )
        return "", default_dt
    return rcept_no, max(rcept_no[:8], default_dt)


async def backfill_one(
    dart: DartFundamentalsClient,
    session: AsyncSession,
    stock_code: str,
    corp_code: str,
    bsns_year: str,
    reprt_code: str,
) -> bool:
    """한 (종목,연도,보고서) 처리. 라인이 존재해 정상 처리되면 True, 응답이 비어있으면 False."""
    lines, fs_div, status = await dart.fetch_statement_lines(corp_code, bsns_year, reprt_code)
    if not lines:
        logger.debug(
            "재무 백필 스킵",
            stock_code=stock_code,
            bsns_year=bsns_year,
            reprt_code=reprt_code,
            reason=f"보고서 없음(status={status})" if status else "API 호출 실패",
        )
        return False
    lines = _dedupe_lines(lines)

    rcept_no, rcept_dt = _resolve_filing(lines, stock_code, bsns_year, reprt_code)
    # 주식총수는 사업보고서에서만 조회한다(호출 예산 절감). 따라서 분기/반기 행은
    # shares_outstanding/eps/bps 가 None 인데, v1 소비는 연간(11011)만 쓰므로 무방하다.
    shares = await dart.fetch_shares_outstanding(corp_code, bsns_year, reprt_code) if reprt_code == "11011" else None
    figures = extract_figures(lines)
    ratios = compute_ratios(figures, shares)

    repo = FundamentalRepository(session)
    await repo.upsert_statement_lines(stock_code, corp_code, bsns_year, reprt_code, fs_div, rcept_no, rcept_dt, lines)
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
) -> bool:
    """유니버스 × 연도 × 보고서 전수 백필. 정상 완료 시 True, DART 한도 초과로 조기 중단 시 False.

    (종목,연도,보고서) 단위마다 성공 시 커밋, 실패 시 롤백 후 경고 로그만 남기고 계속한다.
    롤백 없이 넘어가면 flush 실패로 세션 트랜잭션이 오염돼 이후 모든 종목이 연쇄 실패한다.

    단, DART 일일 호출 한도 초과(020/021)는 계속 돌아봐야 전부 실패하므로 즉시 전체 중단한다.
    반환값 False 는 호출자(main)가 이후 단계를 건너뛰고 중단 사실을 반영하라는 신호다 —
    그렇지 않으면 잘린 백필이 "완료"로 보고된다.

    루프 진입 전 이미 적재된 (종목,연도,보고서) 를 한 번에 조회해두고, 해당 유닛은 DART 호출 없이
    skip 한다 — 분할 실행(일일 한도로 2~3일에 나눠 진행) 시 다음 날 재실행이 전날 적재분을
    재호출하지 않아야 할당량 안에서 전체 유니버스가 수렴한다.
    """
    repo = FundamentalRepository(session)
    already_persisted = await repo.get_persisted_ratio_keys()
    skipped = 0
    persisted = 0
    for entry in universe:
        for year in years:
            for reprt_code in REPRT_CODES:
                if (entry["stock_code"], year, reprt_code) in already_persisted:
                    skipped += 1
                    continue
                try:
                    ok = await backfill_one(dart, session, entry["stock_code"], entry["corp_code"], year, reprt_code)
                    await session.commit()
                    persisted += int(ok)
                except DartQuotaExceededError as e:
                    await session.rollback()
                    logger.error(
                        "DART 호출 한도 초과 — 백필 중단",
                        stock_code=entry["stock_code"],
                        bsns_year=year,
                        reprt_code=reprt_code,
                        persisted=persisted,
                        error=str(e),
                    )
                    return False
                except DartCircuitOpenError as e:
                    await session.rollback()
                    logger.error(
                        "DART 서킷 오픈 — IP 차단 의심, 백필 중단",
                        stock_code=entry["stock_code"],
                        bsns_year=year,
                        reprt_code=reprt_code,
                        persisted=persisted,
                        error=str(e),
                    )
                    return False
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
    logger.info("이미 적재됨 skip", skipped=skipped)
    logger.info("재무 백필 완료", persisted=persisted, skipped=skipped, universe_size=len(universe))
    return True
