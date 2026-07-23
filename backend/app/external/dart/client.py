"""DART Open API 클라이언트"""

import html
import io
import re
import zipfile

import httpx
import structlog

from app.config import settings
from app.external.dart.extractor import extract_quant_hints
from app.external.dart.models import DartDisclosure
from app.external.dart.rate_limit import DartCircuitOpenError, dart_limiter

logger = structlog.get_logger()

DART_BASE_URL = "https://opendart.fss.or.kr/api"


class DartClient:
    """DART 공시 검색 + 본문 조회 클라이언트"""

    def __init__(self, api_key: str | None = None) -> None:
        self._api_key = api_key or settings.dart_api_key

    @staticmethod
    def _decode_text(raw: bytes) -> str:
        for encoding in ("utf-8", "cp949", "euc-kr"):
            try:
                return raw.decode(encoding)
            except UnicodeDecodeError:
                continue
        return raw.decode("utf-8", errors="ignore")

    @staticmethod
    def _clean_markup_text(raw: str) -> str:
        text = re.sub(r"(?is)<script[^>]*>.*?</script>", " ", raw)
        text = re.sub(r"(?is)<style[^>]*>.*?</style>", " ", text)
        text = re.sub(r"(?is)<!--.*?-->", " ", text)
        text = re.sub(r"<[^>]+>", " ", text)
        text = html.unescape(text)
        text = re.sub(r"\s+", " ", text).strip()
        return text

    def _extract_best_document_text(self, content: bytes) -> str:
        candidates: list[str] = []
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as zf:
                for name in zf.namelist():
                    lower = name.lower()
                    if not lower.endswith((".xml", ".xhtml", ".html", ".htm", ".txt")):
                        continue
                    text = self._clean_markup_text(self._decode_text(zf.read(name)))
                    if len(text) >= 200:
                        candidates.append(text)
        except zipfile.BadZipFile:
            return ""

        if not candidates:
            return ""

        def score(text: str) -> tuple[int, int]:
            korean_chars = len(re.findall(r"[가-힣]", text))
            return (korean_chars, len(text))

        best = max(candidates, key=score)
        return best[:4000]

    async def _get_json(self, path: str, params: dict[str, str]) -> dict:
        await dart_limiter.acquire()
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                resp = await client.get(f"{DART_BASE_URL}/{path}", params=params)
                resp.raise_for_status()
                data = resp.json()
        except Exception:
            dart_limiter.record_failure()
            raise
        dart_limiter.record_success()
        return data

    async def get_document_summary(self, rcept_no: str) -> str:
        """공시서류 원본 ZIP에서 실제 본문에 가까운 텍스트를 추출."""
        if not self._api_key:
            return ""

        await dart_limiter.acquire()
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                resp = await client.get(
                    f"{DART_BASE_URL}/document.xml",
                    params={"crtfc_key": self._api_key, "rcept_no": rcept_no},
                )
                if resp.status_code != 200:
                    logger.warning(
                        "DART 본문 조회 실패", rcept_no=rcept_no, status=resp.status_code, size=len(resp.content)
                    )
                    dart_limiter.record_failure()
                    return ""
                if len(resp.content) < 100:
                    # 200 인데 본문이 짧음 = 이 rcept_no 엔 다운로드 가능한 원문이 없다는
                    # 데이터 상태다(전송 실패 아님) — record_failure() 로 세면 안 된다.
                    logger.warning(
                        "DART 본문 조회 실패", rcept_no=rcept_no, status=resp.status_code, size=len(resp.content)
                    )
                    dart_limiter.record_success()
                    return ""
            dart_limiter.record_success()
            text = self._extract_best_document_text(resp.content)
            if not text:
                logger.warning("DART 본문 추출 후보 없음", rcept_no=rcept_no)
            return text
        except Exception as e:
            dart_limiter.record_failure()
            logger.warning("공시 본문 추출 실패", rcept_no=rcept_no, error=str(e))
            return ""

    async def _resolve_corp_code(self, rcept_no: str, rcept_dt: str) -> str:
        for pblntf_ty in ("B", "A", "C", "D", "E"):
            items = await self.search_disclosures(
                bgn_de=rcept_dt,
                end_de=rcept_dt,
                pblntf_ty=pblntf_ty,
                page_count=100,
            )
            for item in items:
                if item.rcept_no == rcept_no:
                    return item.corp_code
        return ""

    async def _get_major_report_item(
        self,
        path: str,
        *,
        corp_code: str,
        bgn_de: str,
        end_de: str,
        rcept_no: str,
    ) -> dict | None:
        if not corp_code:
            return None
        data = await self._get_json(
            path,
            {
                "crtfc_key": self._api_key,
                "corp_code": corp_code,
                "bgn_de": bgn_de,
                "end_de": end_de,
            },
        )
        if data.get("status") != "000":
            return None
        for item in data.get("list", []):
            if item.get("rcept_no") == rcept_no:
                return item
        return None

    async def _get_latest_revenue(self, corp_code: str, base_year: int) -> float | None:
        revenue_names = {"매출액", "영업수익", "수익(매출액)"}
        years = [base_year, base_year - 1]
        report_codes = ["11014", "11012", "11013", "11011"]

        for year in years:
            for report_code in report_codes:
                try:
                    data = await self._get_json(
                        "fnlttSinglAcnt.json",
                        {
                            "crtfc_key": self._api_key,
                            "corp_code": corp_code,
                            "bsns_year": str(year),
                            "reprt_code": report_code,
                        },
                    )
                except DartCircuitOpenError:
                    raise
                except Exception as e:
                    logger.warning(
                        "DART 매출 조회 실패", corp_code=corp_code, year=year, report_code=report_code, error=str(e)
                    )
                    continue

                if data.get("status") != "000":
                    continue

                for item in data.get("list", []):
                    if item.get("account_nm") not in revenue_names:
                        continue
                    amount = item.get("thstrm_add_amount") or item.get("thstrm_amount") or ""
                    if not amount:
                        continue
                    try:
                        return float(str(amount).replace(",", ""))
                    except ValueError:
                        continue
        return None

    async def _build_contract_summary(self, corp_code: str, report_nm: str, rcept_dt: str, body: str) -> str:
        hints = extract_quant_hints(body)
        if not hints.contract_amounts:
            return ""

        amount_eok = max(hints.contract_amounts)
        revenue = await self._get_latest_revenue(corp_code, int(rcept_dt[:4]))
        ratio_pct: float | None = hints.contract_ratio_pct
        if ratio_pct is None and revenue and revenue > 0:
            ratio_pct = amount_eok * 100_000_000 / revenue * 100

        summary = f"{report_nm}. 계약금액 약 {amount_eok:,.1f}억원."
        if ratio_pct is not None:
            summary += f" 최근 매출액 대비 약 {ratio_pct:.1f}%."
        if hints.yoy_pct is not None:
            sign = "+" if hints.yoy_pct >= 0 else ""
            summary += f" 전년 대비 {sign}{hints.yoy_pct:.1f}%."
        if hints.is_turnaround:
            summary += " 흑자전환."
        return summary.strip()

    @staticmethod
    def _build_earnings_summary(report_nm: str, body: str) -> str:
        hints = extract_quant_hints(body)
        parts = [f"{report_nm}."]
        if hints.is_turnaround:
            parts.append("흑자전환이 확인됨.")
        elif hints.yoy_pct is not None:
            sign = "+" if hints.yoy_pct >= 0 else ""
            parts.append(f"전년 대비 {sign}{hints.yoy_pct:.1f}%.")
        if hints.contract_amounts:
            parts.append(f"본문 추출 기준 주요 금액 약 {max(hints.contract_amounts):,.1f}억원.")
        summary = " ".join(parts).strip()
        return summary if summary != f"{report_nm}." else ""

    async def _get_structured_disclosure_summary(self, rcept_no: str, report_nm: str, rcept_dt: str) -> str:
        corp_code = await self._resolve_corp_code(rcept_no, rcept_dt)
        if not corp_code:
            return ""

        try:
            if "자기주식 취득 결정" in report_nm:
                item = await self._get_major_report_item(
                    "tsstkAqDecsn.json",
                    corp_code=corp_code,
                    bgn_de=rcept_dt,
                    end_de=rcept_dt,
                    rcept_no=rcept_no,
                )
                if item:
                    amount = int(item.get("aqpln_prc_ostk") or 0) + int(item.get("aqpln_prc_estk") or 0)
                    shares = int(item.get("aqpln_stk_ostk") or 0) + int(item.get("aqpln_stk_estk") or 0)
                    amount_eok = amount / 100_000_000 if amount else 0
                    return (
                        f"자기주식 취득 결정. 취득예정주식 {shares:,}주. "
                        f"취득예정금액 {amount_eok:,.1f}억원. "
                        f"취득목적 {item.get('aq_pp', '')}. 취득방법 {item.get('aq_mth', '')}. "
                        f"취득예상기간 {item.get('aqexpd_bgd', '')}~{item.get('aqexpd_edd', '')}."
                    ).strip()

            if "자기주식취득 신탁계약 체결 결정" in report_nm:
                item = await self._get_major_report_item(
                    "tsstkAqTrctrCnsDecsn.json",
                    corp_code=corp_code,
                    bgn_de=rcept_dt,
                    end_de=rcept_dt,
                    rcept_no=rcept_no,
                )
                if item:
                    amount = int(item.get("ctr_prc") or 0)
                    amount_eok = amount / 100_000_000 if amount else 0
                    return (
                        f"자기주식취득 신탁계약 체결 결정. 계약금액 {amount_eok:,.1f}억원. "
                        f"계약목적 {item.get('ctr_pp', '')}. 계약체결기관 {item.get('ctr_cns_int', '')}. "
                        f"계약기간 {item.get('ctr_pd_bgd', '')}~{item.get('ctr_pd_edd', '')}."
                    ).strip()
        except DartCircuitOpenError:
            raise
        except Exception as e:
            logger.warning("DART 주요사항 구조화 조회 실패", rcept_no=rcept_no, report_nm=report_nm, error=str(e))

        return ""

    async def get_disclosure_summary(self, rcept_no: str, report_nm: str, rcept_dt: str) -> str:
        """구조화 API와 원문 ZIP을 합쳐 AI 분석용 요약 텍스트를 반환."""
        structured = await self._get_structured_disclosure_summary(rcept_no, report_nm, rcept_dt)
        body = await self.get_document_summary(rcept_no)
        if body and not structured:
            corp_code = await self._resolve_corp_code(rcept_no, rcept_dt)
            if corp_code and any(keyword in report_nm for keyword in ("공급계약", "수주", "계약체결")):
                structured = await self._build_contract_summary(corp_code, report_nm, rcept_dt, body)
            elif any(keyword in report_nm for keyword in ("잠정", "영업(잠정)", "매출액또는손익구조")):
                structured = self._build_earnings_summary(report_nm, body)
        if structured and body:
            return f"{structured}\n\n{body}".strip()
        return structured or body

    async def search_disclosures(
        self,
        bgn_de: str,
        end_de: str | None = None,
        pblntf_ty: str = "B",
        page_count: int = 100,
        max_pages: int = 100,
    ) -> list[DartDisclosure]:
        """공시 검색. pblntf_ty: A=정기, B=주요사항, C=발행, D=지분, E=기타

        DART API는 한 페이지당 최대 100건 반환. max_pages까지 페이지네이션.
        """
        if not self._api_key:
            logger.warning("DART API 키 미설정")
            return []

        all_items: list[dict] = []
        page_no = 1
        while page_no <= max_pages:
            params = {
                "crtfc_key": self._api_key,
                "bgn_de": bgn_de,
                "pblntf_ty": pblntf_ty,
                "page_count": str(page_count),
                "page_no": str(page_no),
                "sort": "date",
                "sort_mth": "desc",
            }
            if end_de:
                params["end_de"] = end_de

            try:
                data = await self._get_json("list.json", params)
            except DartCircuitOpenError:
                raise
            except Exception as e:
                logger.error("DART API 호출 실패", page_no=page_no, error=str(e))
                break

            status = data.get("status", "")
            if status == "013":
                break
            if status != "000":
                logger.error("DART API 오류", status=status, message=data.get("message"))
                break

            page_items = data.get("list", [])
            if not page_items:
                break
            all_items.extend(page_items)

            total_page = int(data.get("total_page", 1))
            if page_no >= total_page:
                break
            page_no += 1

        try:
            items = all_items
            return [
                DartDisclosure(
                    corp_code=item.get("corp_code", ""),
                    corp_name=item.get("corp_name", ""),
                    stock_code=item.get("stock_code", "").strip(),
                    corp_cls=item.get("corp_cls", ""),
                    report_nm=item.get("report_nm", ""),
                    rcept_no=item.get("rcept_no", ""),
                    flr_nm=item.get("flr_nm", ""),
                    rcept_dt=item.get("rcept_dt", ""),
                    rm=item.get("rm", ""),
                )
                for item in items
            ]
        except Exception as e:
            logger.error("DART API 호출 실패", error=str(e))
            return []
