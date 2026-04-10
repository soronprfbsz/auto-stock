"""KIS 종목 마스터 파일 로더"""

import io
import re
import zipfile

import httpx
import structlog

logger = structlog.get_logger(__name__)

_KIS_MASTER_URLS = {
    "kospi": "https://new.real.download.dws.co.kr/common/master/kospi_code.mst.zip",
    "kosdaq": "https://new.real.download.dws.co.kr/common/master/kosdaq_code.mst.zip",
}

# 메모리 캐시: [{code, name, market}, ...]
_stock_master_cache: list[dict[str, str]] = []


async def load_stock_master() -> list[dict[str, str]]:
    """KIS 마스터 파일에서 전 종목 리스트 로드 (메모리 캐시)"""
    global _stock_master_cache
    if _stock_master_cache:
        return _stock_master_cache

    results: list[dict[str, str]] = []
    async with httpx.AsyncClient(timeout=15) as client:
        for market, url in _KIS_MASTER_URLS.items():
            try:
                r = await client.get(url)
                r.raise_for_status()
                z = zipfile.ZipFile(io.BytesIO(r.content))
                data = z.read(z.namelist()[0]).decode("cp949", errors="replace")
                for line in data.strip().split("\n"):
                    short_code = line[:9].strip()
                    code = short_code[-6:] if len(short_code) >= 6 else short_code
                    if not (code.isdigit() and len(code) == 6):
                        continue
                    rest = line[21:]
                    match = re.match(r"^(.+?)\s{2,}", rest)
                    name = match.group(1).strip() if match else rest[:40].strip()
                    if name:
                        results.append({"code": code, "name": name, "market": market})
            except Exception:
                logger.warning("kis_master_download_failed", market=market)

    seen: set[str] = set()
    unique: list[dict[str, str]] = []
    for item in results:
        if item["code"] not in seen:
            seen.add(item["code"])
            unique.append(item)

    _stock_master_cache = unique
    logger.info("stock_master_loaded", count=len(unique))
    return unique


async def get_stock_name(stock_code: str) -> str:
    """종목코드로 종목명 조회 (마스터 파일 기반)"""
    master = await load_stock_master()
    for s in master:
        if s["code"] == stock_code:
            return s["name"]
    return ""


async def search_stocks(query: str) -> list[dict[str, str]]:
    """종목명/코드로 검색 (최대 15건)"""
    master = await load_stock_master()
    q = query.strip().upper()
    results = [
        s for s in master
        if q in s["name"].upper() or q in s["code"]
    ]
    return results[:15]
