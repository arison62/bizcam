# apps/core/api/schemas.py
"""
Schémas Pydantic définissant les enveloppes de réponse API (transport HTTP).
Chaque endpoint retourne un StandardResponse, PaginatedResponse ou ErrorResponse.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Generic, List, Optional, TypeVar

from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger(__name__)

T = TypeVar("T")


class MetaSchema(BaseModel):
    """Métadonnées de réponse pour le traçage et le débogage."""
    model_config = ConfigDict(frozen=True)

    timestamp: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Heure exacte de la production de la réponse.",
    )
    request_id: Optional[str] = Field(
        None,
        description="ID de corrélation pour la traçabilité des logs.",
    )


class PaginationSchema(BaseModel):
    """Métadonnées de pagination."""
    model_config = ConfigDict(frozen=True)

    current_page: int
    page_size: int
    total_items: int
    total_pages: int
    has_next_page: bool


class ErrorDetail(BaseModel):
    """Détail d'une erreur au niveau d'un champ (généralement issu d'une validation)."""
    model_config = ConfigDict(frozen=True)

    field: Optional[str] = Field(None, description="Champ concerné par l'erreur.")
    issue: str = Field(..., description="Message d'erreur lisible.")


class ErrorPayload(BaseModel):
    """Corps structuré d'une erreur."""
    model_config = ConfigDict(frozen=True)

    type: str = Field(..., description="Type de l'erreur (ex: ValidationError, NotFound).")
    details: Optional[List[ErrorDetail]] = Field(
        None, description="Détails de validation, si applicable."
    )


class StandardResponse(BaseModel, Generic[T]):
    """Enveloppe pour la réponse réussie d'une ressource unique."""
    model_config = ConfigDict(frozen=True)

    success: bool = True
    status_code: int = 200
    message: str
    data: Optional[T] = None
    metadata: MetaSchema


class PaginatedResponse(BaseModel, Generic[T]):
    """Enveloppe pour la réponse réussie d'une collection paginée."""
    model_config = ConfigDict(frozen=True)

    success: bool = True
    status_code: int = 200
    message: str
    data: List[T] = Field(default_factory=list)
    pagination: PaginationSchema
    metadata: MetaSchema


class ErrorResponse(BaseModel):
    """Enveloppe standard pour toutes les réponses d'erreur."""
    model_config = ConfigDict(frozen=True)

    success: bool = False
    status_code: int
    message: str
    error: ErrorPayload
    metadata: MetaSchema