"""전략 타입 필터 헬퍼 — 쉼표 구분 다중 전략 지원"""

from sqlalchemy import Column


def parse_strategy_types(raw: str | None) -> list[str] | None:
    """쉼표 구분 전략 타입 문자열을 리스트로 파싱한다.

    - None 또는 빈 문자열 → None (필터 없음, 전체 조회)
    - "swing" → ["swing"]
    - "swing,scalping,daytrading" → ["swing", "scalping", "daytrading"]
    """
    if not raw:
        return None
    types = [t.strip() for t in raw.split(",") if t.strip()]
    return types if types else None


def apply_strategy_filter(query, column: Column, raw: str | None):
    """쿼리에 전략 타입 필터를 적용한다.

    단일 값이면 == 비교, 복수 값이면 .in_() 비교.
    """
    types = parse_strategy_types(raw)
    if types is None:
        return query
    if len(types) == 1:
        return query.where(column == types[0])
    return query.where(column.in_(types))


def strategy_type_condition(column: Column, raw: str | None):
    """filters.append()용 — 조건 객체를 반환한다. None이면 필터 없음."""
    types = parse_strategy_types(raw)
    if types is None:
        return None
    if len(types) == 1:
        return column == types[0]
    return column.in_(types)
