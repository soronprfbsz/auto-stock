"""파생ETF·ETN·ELW 제외 필터.

계좌가 파생ETF 미신청(선택확인서 미징구)이면 KIS 주문이 "파생ETF 거래 불가"로
거부되고, ETN·ELW·신주인수권 등은 스캘핑 universe 로 부적합하다.
순위분석 API(fid_trgt_exls_cls_code=0000000000) 는 이들을 걸러주지 않으므로
스크리너 단계에서 제외한다.
"""

import re

from app.domains.screener.filters.base import ScreenerFilterBase
from app.external.kis.models import RankItem

# 순수 6자리 숫자 = 일반주/일반 ETF. 레터 포함·Q접두 코드는 ETN·ELW·신주인수권 등.
_PLAIN_CODE = re.compile(r"^\d{6}$")

# 코드는 순수 숫자라도 종목명으로 판별되는 파생ETF(레버리지/인버스/선물형)·ETN.
_DERIVATIVE_NAME_TOKENS = ("레버리지", "인버스", "곱버스", "선물", "2X", "ETN")


class DerivativeEtfFilter(ScreenerFilterBase):
    """파생ETF·ETN·ELW 를 universe 에서 제외한다."""

    def passes(self, item: RankItem) -> bool:
        if not _PLAIN_CODE.match(item.stock_code):
            return False
        name = (item.stock_name or "").upper()
        return not any(token in name for token in _DERIVATIVE_NAME_TOKENS)
