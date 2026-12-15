# apps/core/api/responses.py
"""Helpers de construction des enveloppes de succès."""

from __future__ import annotations

from typing import Any, Callable

from apps.core.api.meta import build_meta
from apps.core.api.schemas import PaginatedResponse, PaginationSchema, StandardResponse
from apps.core.dtos import PaginatedResult


def ok(
    data: Any = None,
    message: str = "Opération réussie.",
    *,
    status_code: int = 200,
) -> StandardResponse:
    """Enveloppe pour une ressource unique ou une action (HTTP 200)."""
    return StandardResponse(
        status_code=status_code,
        message=message,
        data=data,
        metadata=build_meta(),
    )


def created(
    data: Any,
    message: str = "Ressource créée.",
) -> tuple[int, StandardResponse]:
    """
    Enveloppe 201 Created.
    Retourne le tuple `(201, StandardResponse)` requis par Django Ninja
    lorsque le routeur déclare `response={201: StandardResponse[T]}`.
    """
    return 201, ok(data, message, status_code=201)


def accepted(
    data: Any = None,
    message: str = "Demande acceptée.",
) -> tuple[int, StandardResponse]:
    """
    Enveloppe 202 Accepted (ex: A8 POST /auth/password/forgot).
    Retourne le tuple `(202, StandardResponse)` requis par Django Ninja.
    """
    return 202, ok(data, message, status_code=202)


def paginated(
    result: PaginatedResult,
    schema: type,
    message: str = "Liste récupérée.",
    *,
    status_code: int = 200,
    transform: Callable[[Any], Any] | None = None,
) -> PaginatedResponse:
    """Convertit un résultat paginé et applique éventuellement une projection par élément."""
    return PaginatedResponse(
        status_code=status_code,
        message=message,
        data=[
            schema.model_validate(transform(item) if transform is not None else item)
            for item in result.items
        ],
        pagination=PaginationSchema(
            current_page=result.page,
            page_size=result.per_page,
            total_items=result.total,
            total_pages=result.pages,
            has_next_page=result.page < result.pages,
        ),
        metadata=build_meta(),
    )