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
from app.external.dart.rate_limit import DartCircuitOpenError, dart_limiter

logger = structlog.get_logger()

DART_BASE_URL = "https://opendart.fss.or.kr/api"


class FinStmtLine(BaseModel):
    account_id: str
    account_nm: str
    sj_div: str
    thstrm_amount: int | None
    rcept_no: str = ""


class DartQuotaExceededError(RuntimeError):
    """DART 일일 호출 한도 초과(status 020/021). 백필 전체를 즉시 중단시킨다."""


# 020=사용한도 초과, 021=조회 가능 회수 초과. 이 상태를 "데이터 없음"으로 흘리면
# 잘린 백필이 성공처럼 보인다.
DART_QUOTA_STATUSES = frozenset({"020", "021"})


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


def _account_key(item: dict, index: int) -> str:
    """(sj_div, account_id) 유니크 키로 쓸 계정 식별자.

    DART 는 비표준 계정에 '-표준계정코드 미사용-' 리터럴을 채워 넣는다(빈값이 아니다).
    그대로 쓰면 한 보고서의 모든 비표준 계정이 같은 키로 뭉개져 원천 라인이 유실되므로,
    account_nm + ord(계정 정렬 순서)로 보고서 내 결정적 키를 합성한다(멱등성 유지).
    """
    account_id = (item.get("account_id") or "").strip()
    if account_id and not account_id.startswith("-"):
        return account_id
    account_nm = item.get("account_nm", "")
    ordinal = str(item.get("ord") or "").strip() or str(index)
    return f"{account_nm[:90]}#{ordinal}"  # account_id 컬럼은 100자 상한, account_nm 은 200자까지


def parse_statement_lines(payload: dict) -> list[FinStmtLine]:
    if payload.get("status") != "000":
        return []
    lines: list[FinStmtLine] = []
    for index, item in enumerate(payload.get("list", [])):
        lines.append(
            FinStmtLine(
                account_id=_account_key(item, index),
                account_nm=item.get("account_nm", ""),
                sj_div=item.get("sj_div", ""),
                thstrm_amount=_to_int(item.get("thstrm_amount")),
                rcept_no=(item.get("rcept_no") or "").strip(),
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
        # 우선주 행이 뒤에 오면 보통주 DPS 를 덮어쓴다 → 보통주(또는 종류 미표기)만 채택.
        # DART 는 집계행에 자리표시자 대시(-, —)를 채우기도 하는데, 이를 실제 우선주로
        # 오인하면 total_dividend/payout_ratio 가 통째로 유실된다 → 미표기와 동일 취급.
        stock_knd = (item.get("stock_knd") or "").strip()
        if stock_knd not in ("", "-", "—") and "보통주" not in stock_knd:
            continue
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
        await dart_limiter.acquire()
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                resp = await client.get(f"{DART_BASE_URL}/{path}", params={**params, "crtfc_key": self._api_key})
                resp.raise_for_status()
                data = resp.json()
        except Exception:
            dart_limiter.record_failure()
            raise
        dart_limiter.record_success()
        return data

    @staticmethod
    def _raise_if_quota_exceeded(payload: dict, api: str) -> str:
        """DART status 를 반환하고, 한도 초과(020/021)면 예외로 승격한다."""
        status = str(payload.get("status") or "")
        if status in DART_QUOTA_STATUSES:
            raise DartQuotaExceededError(f"{api} status={status} message={payload.get('message', '')}")
        return status

    async def fetch_statement_lines(
        self, corp_code: str, bsns_year: str, reprt_code: str
    ) -> tuple[list[FinStmtLine], str, str]:
        """(lines, fs_div, status). status 는 마지막으로 관측한 DART status('' = 호출 자체 실패)."""
        if not self._api_key:
            return [], "", ""
        last_status = ""
        for fs_div in ("CFS", "OFS"):
            try:
                payload = await self._get_json(
                    "fnlttSinglAcntAll.json",
                    {"corp_code": corp_code, "bsns_year": bsns_year, "reprt_code": reprt_code, "fs_div": fs_div},
                )
            except DartCircuitOpenError:
                raise
            except Exception as e:
                logger.warning(
                    "DART 재무제표 조회 실패",
                    corp_code=corp_code,
                    bsns_year=bsns_year,
                    reprt_code=reprt_code,
                    fs_div=fs_div,
                    error=str(e),
                )
                # 이전 fs_div 시도의 status(예: 013=보고서없음)가 여기 남아있으면,
                # 이번 시도가 네트워크 오류로 실패했는데도 "보고서 없음"으로 오분류된다.
                last_status = ""
                continue
            last_status = self._raise_if_quota_exceeded(payload, "fnlttSinglAcntAll")
            try:
                lines = parse_statement_lines(payload)
            except Exception as e:
                logger.warning(
                    "DART 재무제표 파싱 실패",
                    corp_code=corp_code,
                    bsns_year=bsns_year,
                    reprt_code=reprt_code,
                    fs_div=fs_div,
                    error=str(e),
                )
                continue
            if lines:
                return lines, fs_div, last_status
        return [], "", last_status

    async def fetch_shares_outstanding(self, corp_code: str, bsns_year: str, reprt_code: str) -> int | None:
        if not self._api_key:
            return None
        try:
            payload = await self._get_json(
                "stockTotqySttus.json",
                {"corp_code": corp_code, "bsns_year": bsns_year, "reprt_code": reprt_code},
            )
        except DartCircuitOpenError:
            raise
        except Exception as e:
            logger.warning("DART 주식총수 조회 실패", corp_code=corp_code, error=str(e))
            return None
        self._raise_if_quota_exceeded(payload, "stockTotqySttus")
        try:
            return parse_shares_outstanding(payload)
        except Exception as e:
            logger.warning("DART 주식총수 파싱 실패", corp_code=corp_code, error=str(e))
            return None

    async def fetch_dividend(self, corp_code: str, bsns_year: str, reprt_code: str) -> dict:
        empty = {"dps": None, "total_dividend": None, "payout_ratio": None}
        if not self._api_key:
            return empty
        try:
            payload = await self._get_json(
                "alotMatter.json",
                {"corp_code": corp_code, "bsns_year": bsns_year, "reprt_code": reprt_code},
            )
        except DartCircuitOpenError:
            raise
        except Exception as e:
            logger.warning("DART 배당 조회 실패", corp_code=corp_code, error=str(e))
            return empty
        self._raise_if_quota_exceeded(payload, "alotMatter")
        try:
            return parse_dividend(payload)
        except Exception as e:
            logger.warning("DART 배당 파싱 실패", corp_code=corp_code, error=str(e))
            return empty

    async def fetch_corp_code_map(self) -> dict[str, str]:
        if not self._api_key:
            return {}
        await dart_limiter.acquire()
        try:
            async with httpx.AsyncClient(timeout=60) as client:
                resp = await client.get(f"{DART_BASE_URL}/corpCode.xml", params={"crtfc_key": self._api_key})
                resp.raise_for_status()
            mapping = parse_corp_code_zip(resp.content)
        except DartCircuitOpenError:
            raise
        except Exception as e:
            dart_limiter.record_failure()
            logger.error("DART corpCode 조회 실패", error=str(e))
            return {}
        dart_limiter.record_success()
        return mapping
