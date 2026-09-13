"""
apps/core/dtos.py — Core DTOs using Pydantic.

All business DTOs MUST inherit from `BaseDTO`, never directly from
`pydantic.BaseModel`. This guarantees a consistent `from_model()` /
`from_queryset()` contract across all domains (iam, catalog, inventory, …).

Pydantic is chosen over dataclasses or DRF serializers because it provides a
unified validation and serialization layer that works identically with:
- Django Ninja (API contracts),
- Inertia (React props via `model_dump()`),
- and unit tests.

`Generic[T]` is reserved exclusively for container types (like `PaginatedResult`),
never for concrete DTOs themselves.
"""

from __future__ import annotations

from typing import Generic, List, Optional, Type, TypeVar

from django.db.models import Model, QuerySet
from pydantic import BaseModel, ConfigDict

T = TypeVar("T", bound="BaseDTO")


class BaseDTO(BaseModel):
    """Foundation DTO with standard ORM conversion helpers.

    `from_attributes=True` enables direct `model_validate(instance)` on
    Django models.
    """

    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        str_strip_whitespace=True,
    )

    @classmethod
    def from_model(cls: Type[T], instance: Optional[Model]) -> Optional[T]:
        """Convert a single Django model instance into a DTO.

        Override this method when your DTO exposes computed or annotated fields.
        Important: If a computed field is required, always give it a default
        value in the DTO definition (e.g., `computed: str = ""`). Otherwise,
        `model_validate` will raise a `Field required` error *before* your
        override logic (`model_copy(update=...)`) can even run.
        """
        if instance is None:
            return None
        return cls.model_validate(instance)

    @classmethod
    def from_queryset(cls: Type[T], queryset: "QuerySet") -> List[T]:
        """Convert a QuerySet into a list of DTOs.

        This materialises the query entirely. Use only on querysets that have
        already been sliced or paginated upstream.
        """
        return [dto for dto in (cls.from_model(obj) for obj in queryset) if dto is not None]

    @classmethod
    def from_models(cls: Type[T], instances: List[Model]) -> List[T]:
        """Convert a pre-materialised list of model instances into DTOs."""
        return [dto for dto in (cls.from_model(obj) for obj in instances) if dto is not None]


class PaginatedResult(BaseDTO, Generic[T]):
    """Generic pagination envelope.

    This is the only class in this module that inherits from `Generic[T]`
    because it is a container.

    Example:
        PaginatedResult[UserListItemDTO](
            items=users,
            total=100,
            page=1,
            per_page=20,
            pages=5
        )
    """

    items: List[T]
    total: int
    page: int
    per_page: int
    pages: int