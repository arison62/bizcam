# apps/core/dtos.py
"""
DTOs de base utilisant Pydantic.
Tous les DTOs métier doivent hériter de `BaseDTO` pour garantir un contrat
cohérent de conversion depuis l'ORM Django.
"""

from __future__ import annotations

import logging
from typing import Generic, List, Optional, Type, TypeVar, overload

from django.db.models import Model, QuerySet
from pydantic import BaseModel, ConfigDict

logger = logging.getLogger(__name__)

T = TypeVar("T", bound="BaseDTO")


class BaseDTO(BaseModel):
    """
    DTO fondamental avec utilitaires de conversion ORM.
    `from_attributes=True` permet la validation directe depuis une instance Django.
    """

    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        str_strip_whitespace=True,
    )

    @overload
    @classmethod
    def from_model(cls: Type[T], instance: Model) -> T: ...

    @overload
    @classmethod
    def from_model(cls: Type[T], instance: None) -> None: ...

    @classmethod
    def from_model(cls: Type[T], instance: Optional[Model]) -> Optional[T]:
        """
        Convertit une instance de modèle Django en DTO.
        À surcharger (override) lors de l'utilisation de champs calculés ou annotés.
        """
        if instance is None:
            return None
        return cls.model_validate(instance)

    @classmethod
    def from_queryset(cls: Type[T], queryset: QuerySet) -> List[T]:
        """
        Convertit un QuerySet en liste de DTOs.
        Le QuerySet doit obligatoirement avoir été paginé ou limité en amont.
        """
        return [dto for dto in (cls.from_model(obj) for obj in queryset) if dto is not None]

    @classmethod
    def from_models(cls: Type[T], instances: List[Model]) -> List[T]:
        """Convertit une liste pré-matérialisée d'instances Django en DTOs."""
        return [dto for dto in (cls.from_model(obj) for obj in instances) if dto is not None]


class PaginatedResult(BaseDTO, Generic[T]):
    """Conteneur générique pour les résultats de pagination."""

    items: List[T]
    total: int
    page: int
    per_page: int
    pages: int