from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

T = TypeVar("T")


class CamelModel(BaseModel):
    """모든 API 스키마의 Base - snake_case -> camelCase 자동 변환"""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
    )


class Pagination(CamelModel):
    """페이지네이션 정보"""

    page: int
    per_page: int
    total_count: int
    total_pages: int


class ListResponse(CamelModel, Generic[T]):
    """페이지네이션 없는 목록 응답"""

    items: list[T]


class PaginatedResponse(CamelModel, Generic[T]):
    """페이지네이션 있는 목록 응답"""

    items: list[T]
    pagination: Pagination
