# apps/core/pagination.py
"""
Pagination centralisée et typée.
Convertit un QuerySet en un résultat paginé typé (PaginatedResult[DTO]).
"""

from __future__ import annotations

import logging
from typing import Type, TypeVar

from django.core.paginator import Paginator
from django.db.models import QuerySet

from apps.core.dtos import BaseDTO, PaginatedResult

logger = logging.getLogger(__name__)

DTOT = TypeVar("DTOT", bound=BaseDTO)

DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100


def paginate_queryset(
    queryset: QuerySet,
    dto_class: Type[DTOT],
    page: int = 1,
    per_page: int = DEFAULT_PAGE_SIZE,
) -> PaginatedResult[DTOT]:
    """
    Pagine un QuerySet et retourne un PaginatedResult contenant les DTOs.
    La taille de la page est strictement limitée par MAX_PAGE_SIZE.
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