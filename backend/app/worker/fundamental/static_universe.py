"""DART 전용 정적 유니버스 빌더 (KIS 시세 TR 권한 불가 우회).

v1 유니버스 정의: KIS `inquire-price`/`search-stock-info` 가 이 계정에서
EGW00121(권한 없음)로 거부돼 시가총액을 조회할 수 없다. 대신 DART 재무제표의
**매출액**을 규모 프록시로 써서 상위 top_n 을 뽑는다.

매출액 대신 자기자본(총계)을 규모 지표로 쓰면 유니버스 선정 자체가 전략이
거래하는 PBR 밸류 시그널(자기자본 기반)과 얽혀버린다 — 자기자본이 큰(즉
PBR 분모가 큰) 종목이 선정 단계에서 이미 유리/불리해지는 순환 편향이 생긴다.
매출액은 이 얽힘이 없어 규모 프록시로 채택했다. 금융/지주사처럼 매출액이
없는(또는 0인) 보고서만 자기자본으로 폴백한다.

이 규모 프록시는 시가총액이 아니다 — `market_cap_oku` 컬럼은 의도적으로
NULL 로 남겨 이후 소비자가 시총으로 오인하지 않게 한다.
"""

import asyncio

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.fundamental.repositories import FundamentalRepository
from app.external.dart.fundamentals import DartFundamentalsClient, DartQuotaExceededError, extract_figures
from app.external.dart.rate_limit import DartCircuitOpenError

logger = structlog.get_logger()

REPRT_CODE_ANNUAL = "11011"

# 조회 성공률이 이보다 낮으면 "규모 상위 N"이 부분 표본에서 뽑힌 왜곡된 앵커가 된다.
MIN_LOOKUP_SUCCESS_RATE = 0.3


def rank_by_size(
    sizes: dict[str, int],
    corp_map: dict[str, str],
    names: dict[str, str],
    top_n: int = 300,
) -> list[dict]:
    """corp_code 가 있고 규모(매출액/자기자본 폴백)가 양수인 종목만, 규모 내림차순 상위 top_n.

    동률은 stock_code 오름차순으로 결정적으로 정렬한다(이전 빌더는 동률 순서가 비결정적이었음).
    """
    codes = [code for code, size in sizes.items() if code in corp_map and size is not None and size > 0]
    codes.sort(key=lambda code: (-sizes[code], code))
    return [
        {
            "stock_code": code,
            "corp_code": corp_map[code],
            "market": None,
            "name": names.get(code) or None,
            "market_cap_oku": None,
        }
        for code in codes[:top_n]
    ]


async def build_static_universe(
    dart: DartFundamentalsClient,
    session: AsyncSession,
    base_year: str,
    top_n: int = 300,
    concurrency: int = 1,
) -> int:
    """corpCode 로 상장사 목록 → 각 매출액(자기자본 폴백) 조회 → 상위 top_n 적재.

    유니버스는 이후 모든 백필·백테스트의 앵커라 부분 실패로 왜곡된 채 적재되면 안 된다.
    조회 성공률이 MIN_LOOKUP_SUCCESS_RATE 미만이면 아무것도 쓰지 않고 중단한다.

    concurrency 기본값은 1(순차 실행)이다 — 2026-07-23 사고에서 concurrency=5 로
    수천 종목을 동시 발사해 DART 가 서버 IP를 차단했다. 벌크 스캔은 반드시 직렬로 돈다.
    """
    corp_map = await dart.fetch_corp_code_map()
    logger.info("corpCode 로드", listed=len(corp_map))
    if not corp_map:
        logger.error("corpCode 가 비어 유니버스를 만들 수 없음 — 중단")
        return 0

    sem = asyncio.Semaphore(concurrency)
    sizes: dict[str, int] = {}
    names: dict[str, str] = {}
    prev_year = str(int(base_year) - 1)
    abort = False

    async def _size(code: str, corp_code: str) -> None:
        nonlocal abort
        if abort:
            return
        async with sem:
            if abort:
                return
            try:
                lines, _, _ = await dart.fetch_statement_lines(corp_code, base_year, REPRT_CODE_ANNUAL)
                if not lines:
                    # 최신 연도 보고서가 아직 제출되지 않은 회사가 많다 — 전년으로 1회 재시도.
                    lines, _, _ = await dart.fetch_statement_lines(corp_code, prev_year, REPRT_CODE_ANNUAL)
                if not lines:
                    return
                figures = extract_figures(lines)
                size = figures.revenue
                if size is None or size <= 0:
                    # 금융/지주사 등 매출액 계정이 없는 보고서는 자기자본으로 폴백.
                    size = figures.total_equity
                if size is None or size <= 0:
                    return
                sizes[code] = size
            except (DartCircuitOpenError, DartQuotaExceededError):
                # DART 가 IP 차단됐거나(서킷) 일일 호출 한도를 소진했다(한도초과, HTTP 200
                # 이라 record_success() 가 돌아 서킷은 안 열림) — 어느 쪽이든 나머지 종목을
                # 계속 두드리면 안 된다.
                abort = True
                raise
            except Exception as e:
                logger.debug("규모 조회 실패", stock_code=code, error=str(e))

    try:
        await asyncio.gather(*(_size(code, corp_code) for code, corp_code in corp_map.items()))
    except DartCircuitOpenError:
        logger.error("DART 서킷 오픈 — IP 차단 의심, 유니버스 스캔 중단(미적재)")
        return 0
    except DartQuotaExceededError:
        logger.error("DART 호출 한도 초과 — 유니버스 스캔 중단(미적재)")
        return 0

    success_rate = len(sizes) / len(corp_map)
    logger.info("유니버스 규모 조회 성공률", looked_up=len(sizes), listed=len(corp_map), success_rate=success_rate)
    if success_rate < MIN_LOOKUP_SUCCESS_RATE:
        logger.error(
            "유니버스 규모 조회 성공률 미달 — 중단",
            success_rate=success_rate,
            threshold=MIN_LOOKUP_SUCCESS_RATE,
            looked_up=len(sizes),
            listed=len(corp_map),
        )
        return 0

    entries = rank_by_size(sizes, corp_map, names, top_n=top_n)

    repo = FundamentalRepository(session)
    inserted = await repo.upsert_universe(entries)
    await session.commit()
    logger.info("정적 유니버스 적재", selected=len(entries), inserted=inserted)
    return inserted
