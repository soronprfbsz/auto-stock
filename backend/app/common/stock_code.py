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


# ETN/ELW 등 KIS API 조회 시 Q접두사가 필요한 종목 판별용
_PURE_DIGIT = re.compile(r"^\d{6}$")


def kis_query_code(stock_code: str) -> list[str]:
    """KIS API 조회 시 시도할 종목코드 목록을 반환.

    일반 종목: ["005930"]
    ETN 등(숫자 6자리인데 가격 0): ["530107", "Q530107"]
    이미 접두사 포함: ["Q530107"]
    """
    code = stock_code.strip()
    if _PURE_DIGIT.match(code):
        return [code, f"Q{code}"]
    return [code]
