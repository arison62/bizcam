# apps/core/api/pagination.py
"""Schéma de requête de pagination, réutilisé par tous les endpoints de liste."""

from __future__ import annotations

from ninja import Field, FilterSchema

MAX_PER_PAGE = 100
DEFAULT_PER_PAGE = 20


class PaginationQuery(FilterSchema):
    """Usage : `def view(request, q: Query[PaginationQuery])`."""

    page: int = Field(1, ge=1, description="Numéro de page (≥ 1).")
    per_page: int = Field(
        DEFAULT_PER_PAGE,
        ge=1,
        le=MAX_PER_PAGE,
        description=f"Éléments par page (1 à {MAX_PER_PAGE}).",
    )
