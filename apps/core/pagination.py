"""
apps/core/pagination.py — Typed pagination, single source of truth.

Used by `BaseRepository.paginate()` and callable directly from Services or
management commands (when instantiating a full Repository is overkill).

This implementation intentionally does NOT rely on Ninja's built-in
`PaginationBase` / `@paginate` decorator to avoid conflicts with the
uniform `ApiResponse` envelope. The input is `PaginationQuery` from
`apps/core/api/schemas.py`; the output is `PaginatedResult[DTO]`.

All pagination logic is centralized here — one implementation, not two.
"""

from __future__ import annotations

from typing import Type, TypeVar

from django.core.paginator import Paginator
from django.db.models import QuerySet

from apps.core.dtos import BaseDTO, PaginatedResult

DTOT = TypeVar("DTOT", bound=BaseDTO)

DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100


def paginate_queryset(
    queryset: "QuerySet",
    dto_class: Type[DTOT],
    page: int = 1,
    per_page: int = DEFAULT_PAGE_SIZE,
) -> PaginatedResult[DTOT]:
    """Paginate an already filtered/scoped QuerySet and return a typed `PaginatedResult`.

    The QuerySet must not have left the Repository/Service layer before this call.

    `per_page` is clamped to `MAX_PAGE_SIZE` as a final abuse-prevention guard,
    even if the caller (e.g., an endpoint) failed to validate user input.
    """
    per_page = min(max(per_page, 1), MAX_PAGE_SIZE)
    page = max(page, 1)

    paginator = Paginator(queryset, per_page)
    page_obj = paginator.get_page(page)

    return PaginatedResult[dto_class](
        items=dto_class.from_models(list(page_obj.object_list)),
        total=paginator.count,
        page=page_obj.number,
        per_page=per_page,
        pages=paginator.num_pages,
    )