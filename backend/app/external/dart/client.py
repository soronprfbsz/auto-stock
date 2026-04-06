"""DART Open API 클라이언트"""

import httpx
import structlog

from app.config import settings
from app.external.dart.models import DartDisclosure

logger = structlog.get_logger()

DART_BASE_URL = "https://opendart.fss.or.kr/api"


class DartClient:
    """DART 공시 검색 + 본문 조회 클라이언트"""

    def __init__(self, api_key: str | None = None) -> None:
        self._api_key = api_key or settings.dart_api_key

    async def get_document_summary(self, rcept_no: str) -> str:
        """공시서류 원본 ZIP에서 텍스트 추출 (최대 2000자)"""
        if not self._api_key:
            return ""

        import io
        import re
        import zipfile

        try:
            async with httpx.AsyncClient(timeout=20) as client:
                resp = await client.get(
                    f"{DART_BASE_URL}/document.xml",
                    params={"crtfc_key": self._api_key, "rcept_no": rcept_no},
                )
                if resp.status_code != 200 or len(resp.content) < 100:
                    logger.warning("DART 본문 조회 실패", rcept_no=rcept_no, status=resp.status_code, size=len(resp.content))
                    return ""

            with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
                for name in zf.namelist():
                    if name.endswith(".xml"):
                        raw = zf.read(name).decode("utf-8", errors="ignore")
                        text = re.sub(r"<[^>]+>", " ", raw)
                        text = re.sub(r"\s+", " ", text).strip()
                        return text[:2000]
            return ""
        except Exception as e:
            logger.warning("공시 본문 추출 실패", rcept_no=rcept_no, error=str(e))
            return ""

    async def search_disclosures(
        self,
        bgn_de: str,
        end_de: str | None = None,
        pblntf_ty: str = "B",
        page_count: int = 100,
    ) -> list[DartDisclosure]:
        """공시 검색. pblntf_ty: A=정기, B=주요사항, C=발행, D=지분, E=기타"""
        if not self._api_key:
            logger.warning("DART API 키 미설정")
            return []

        params = {
            "crtfc_key": self._api_key,
            "bgn_de": bgn_de,
            "pblntf_ty": pblntf_ty,
            "page_count": str(page_count),
            "sort": "date",
            "sort_mth": "desc",
        }
        if end_de:
            params["end_de"] = end_de

        try:
            async with httpx.AsyncClient(timeout=15) as client:
                resp = await client.get(f"{DART_BASE_URL}/list.json", params=params)
                resp.raise_for_status()
                data = resp.json()

            status = data.get("status", "")
            if status == "013":
                return []

            if status != "000":
                logger.error("DART API 오류", status=status, message=data.get("message"))
                return []

            items = data.get("list", [])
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
