"""DART 공시 폴링 수집기"""

from datetime import datetime

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.market.timezone import KST
from app.domains.disclosure.models import Disclosure
from app.external.dart.client import DartClient

logger = structlog.get_logger()

POSITIVE_KEYWORDS = [
    "잠정", "영업(잠정)", "매출액또는손익구조",          # 실적
    "수주", "공급계약", "납품계약", "신규계약", "계약체결",  # 계약
    "자기주식취득", "자기주식소각",                       # 자사주
    "양산", "승인", "인허가", "허가",                     # 승인/양산
    "임상", "FDA", "특허", "독점",                        # 바이오/기술 이벤트
]
EXCLUDE_KEYWORDS = [
    "유상증자", "전환사채", "신주인수권부사채", "교환사채",  # 희석
    "관리종목", "상장폐지", "감사의견거절",                  # 위험
    "소송", "조회공시", "기재정정", "첨부정정",              # 불확실성
    "풍문", "해명", "횡령", "배임",                         # 루머/사건
]


class SwingDisclosureCollector:
    """DART 공시를 수집하여 DB에 저장"""

    def __init__(self, db: AsyncSession, trading_mode: str = "mock") -> None:
        self._db = db
        self._dart = DartClient()
        self._trading_mode = trading_mode

    async def collect_today(self) -> list[Disclosure]:
        """오늘 발표된 주요사항 공시를 수집하여 DB에 저장"""
        today = datetime.now(KST).strftime("%Y%m%d")

        disclosures_b = await self._dart.search_disclosures(bgn_de=today, pblntf_ty="B")
        disclosures_a = await self._dart.search_disclosures(bgn_de=today, pblntf_ty="A")
        all_disclosures = disclosures_b + disclosures_a

        saved = []
        for d in all_disclosures:
            if not d.is_listed:
                continue

            existing = (await self._db.execute(
                select(Disclosure).where(
                    Disclosure.rcept_no == d.rcept_no,
                    Disclosure.trading_mode == self._trading_mode,
                )
            )).scalar_one_or_none()
            if existing:
                continue

            exclude_reason = self._check_exclude(d.report_nm)

            disclosure = Disclosure(
                rcept_no=d.rcept_no,
                stock_code=d.stock_code,
                corp_name=d.corp_name,
                report_nm=d.report_nm,
                rcept_dt=d.rcept_dt,
                corp_cls=d.corp_cls,
                exclude_reason=exclude_reason,
                trading_mode=self._trading_mode,
            )
            self._db.add(disclosure)
            saved.append(disclosure)

        if saved:
            await self._db.commit()
            logger.info("공시 수집 완료", strategy="swing", count=len(saved), date=today)

        return saved

    @staticmethod
    def _check_exclude(report_nm: str) -> str | None:
        for keyword in EXCLUDE_KEYWORDS:
            if keyword in report_nm:
                return keyword
        return None

    @staticmethod
    def is_positive_disclosure(report_nm: str) -> bool:
        return any(kw in report_nm for kw in POSITIVE_KEYWORDS)
