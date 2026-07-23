"""DART 재무제표·주식총수·배당·corpCode 파서 (순수) + 클라이언트 (I/O)."""

import io
import math
import re
import xml.etree.ElementTree as ET
import zipfile

import httpx
import structlog
from pydantic import BaseModel

from app.config import settings

logger = structlog.get_logger()

DART_BASE_URL = "https://opendart.fss.or.kr/api"


class FinStmtLine(BaseModel):
    account_id: str
    account_nm: str
    sj_div: str
    thstrm_amount: int | None


class FundamentalFigures(BaseModel):
    revenue: int | None = None
    operating_income: int | None = None
    net_income: int | None = None
    total_equity: int | None = None
    total_liabilities: int | None = None
    operating_cash_flow: int | None = None


# canonical 필드 → account_nm 후보(정확 일치). 한국 XBRL 계정명 변주 대응.
ACCOUNT_MAP: dict[str, set[str]] = {
    "revenue": {"매출액", "영업수익", "수익(매출액)", "매출"},
    "operating_income": {"영업이익", "영업이익(손실)"},
    "net_income": {"당기순이익", "당기순이익(손실)", "당기순이익(당기순손실)"},
    "total_equity": {"자본총계"},
    "total_liabilities": {"부채총계"},
    "operating_cash_flow": {"영업활동현금흐름", "영업활동으로인한현금흐름", "영업활동으로 인한 현금흐름"},
}


def _to_int(raw: object) -> int | None:
    if raw is None:
        return None
    s = str(raw).replace(",", "").strip()
    if not s or s in ("-", "—"):
        return None
    try:
        f = float(s)
    except ValueError:
        return None
    if not math.isfinite(f):
        return None
    return int(f)


def _to_float(raw: object) -> float | None:
    if raw is None:
        return None
    s = str(raw).replace(",", "").strip()
    if not s or s in ("-", "—"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def parse_statement_lines(payload: dict) -> list[FinStmtLine]:
    if payload.get("status") != "000":
        return []
    lines: list[FinStmtLine] = []
    for item in payload.get("list", []):
        lines.append(
            FinStmtLine(
                account_id=item.get("account_id") or item.get("account_nm", ""),
                account_nm=item.get("account_nm", ""),
                sj_div=item.get("sj_div", ""),
                thstrm_amount=_to_int(item.get("thstrm_amount")),
            )
        )
    return lines


def extract_figures(lines: list[FinStmtLine]) -> FundamentalFigures:
    result: dict[str, int | None] = {k: None for k in ACCOUNT_MAP}
    for canonical, names in ACCOUNT_MAP.items():
        for line in lines:
            if line.account_nm in names and line.thstrm_amount is not None:
                result[canonical] = line.thstrm_amount
                break
    return FundamentalFigures(**result)


def _safe_div(a: int | None, b: int | None) -> float | None:
    if a is None or b is None or b == 0:
        return None
    return a / b


def compute_ratios(fig: FundamentalFigures, shares: int | None) -> dict:
    return {
        "roe": _safe_div(fig.net_income, fig.total_equity),
        "debt_ratio": _safe_div(fig.total_liabilities, fig.total_equity),
        "operating_margin": _safe_div(fig.operating_income, fig.revenue),
        "net_margin": _safe_div(fig.net_income, fig.revenue),
        "eps": _safe_div(fig.net_income, shares),
        "bps": _safe_div(fig.total_equity, shares),
    }


def parse_shares_outstanding(payload: dict) -> int | None:
    """stockTotqySttus: 보통주 발행총수(istc_totqy)."""
    if payload.get("status") != "000":
        return None
    for item in payload.get("list", []):
        se = (item.get("se") or "").strip()
        if se.startswith("보통주"):
            return _to_int(item.get("istc_totqy"))
    return None


def parse_dividend(payload: dict) -> dict:
    """alotMatter: 주당 현금배당금 / 총액 / 배당성향."""
    out: dict[str, object] = {"dps": None, "total_dividend": None, "payout_ratio": None}
    if payload.get("status") != "000":
        return out
    for item in payload.get("list", []):
        se = (item.get("se") or "").replace(" ", "")
        val = item.get("thstrm")
        if "주당현금배당금" in se:
            out["dps"] = _to_int(val)
        elif "현금배당금총액" in se:
            out["total_dividend"] = _to_int(val)
        elif "현금배당성향" in se:
            out["payout_ratio"] = _to_float(val)
    return out


def parse_corp_code_zip(content: bytes) -> dict[str, str]:
    """corpCode.xml ZIP → {stock_code: corp_code} (상장사=stock_code 6자리만)."""
    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        name = next(n for n in zf.namelist() if n.lower().endswith(".xml"))
        raw = zf.read(name)
    root = ET.fromstring(raw)
    mapping: dict[str, str] = {}
    for node in root.findall("list"):
        stock_code = (node.findtext("stock_code") or "").strip()
        corp_code = (node.findtext("corp_code") or "").strip()
        if re.fullmatch(r"\d{6}", stock_code) and corp_code:
            mapping[stock_code] = corp_code
    return mapping


class DartFundamentalsClient:
    """DART 재무제표·주식총수·배당·corpCode 수집 (I/O)."""

    def __init__(self, api_key: str | None = None) -> None:
        self._api_key = api_key or settings.dart_api_key

    async def _get_json(self, path: str, params: dict) -> dict:
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.get(f"{DART_BASE_URL}/{path}", params={**params, "crtfc_key": self._api_key})
            resp.raise_for_status()
            return resp.json()

    async def fetch_statement_lines(
        self, corp_code: str, bsns_year: str, reprt_code: str
    ) -> tuple[list[FinStmtLine], str]:
        if not self._api_key:
            return [], ""
        for fs_div in ("CFS", "OFS"):
            try:
                payload = await self._get_json(
                    "fnlttSinglAcntAll.json",
                    {"corp_code": corp_code, "bsns_year": bsns_year, "reprt_code": reprt_code, "fs_div": fs_div},
                )
                lines = parse_statement_lines(payload)
            except Exception as e:
                logger.warning(
                    "DART 재무제표 조회 실패",
                    corp_code=corp_code,
                    bsns_year=bsns_year,
                    reprt_code=reprt_code,
                    fs_div=fs_div,
                    error=str(e),
                )
                continue
            if lines:
                return lines, fs_div
        return [], ""

    async def fetch_shares_outstanding(self, corp_code: str, bsns_year: str, reprt_code: str) -> int | None:
        if not self._api_key:
            return None
        try:
            payload = await self._get_json(
                "stockTotqySttus.json",
                {"corp_code": corp_code, "bsns_year": bsns_year, "reprt_code": reprt_code},
            )
            return parse_shares_outstanding(payload)
        except Exception as e:
            logger.warning("DART 주식총수 조회 실패", corp_code=corp_code, error=str(e))
            return None

    async def fetch_dividend(self, corp_code: str, bsns_year: str, reprt_code: str) -> dict:
        if not self._api_key:
            return {"dps": None, "total_dividend": None, "payout_ratio": None}
        try:
            payload = await self._get_json(
                "alotMatter.json",
                {"corp_code": corp_code, "bsns_year": bsns_year, "reprt_code": reprt_code},
            )
            return parse_dividend(payload)
        except Exception as e:
            logger.warning("DART 배당 조회 실패", corp_code=corp_code, error=str(e))
            return {"dps": None, "total_dividend": None, "payout_ratio": None}

    async def fetch_corp_code_map(self) -> dict[str, str]:
        if not self._api_key:
            return {}
        try:
            async with httpx.AsyncClient(timeout=60) as client:
                resp = await client.get(f"{DART_BASE_URL}/corpCode.xml", params={"crtfc_key": self._api_key})
                resp.raise_for_status()
            return parse_corp_code_zip(resp.content)
        except Exception as e:
            logger.error("DART corpCode 조회 실패", error=str(e))
            return {}
