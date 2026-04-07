"""종목코드 정규화 유틸리티"""

import re


_PREFIXED_CODE_PATTERN = re.compile(r"^[A-Z]+(\d{6})$")


def normalize_stock_code(stock_code: str | None) -> str:
    """DB 저장/조회용 종목코드를 6자리 숫자 기준으로 정규화."""
    if not stock_code:
        return ""

    code = stock_code.strip().upper()
    match = _PREFIXED_CODE_PATTERN.match(code)
    if match:
        return match.group(1)
    return code
