# apps/iam/api/schemas/common.py
"""Schémas transverses aux routeurs IAM (§5.1 de la spécification)."""

from __future__ import annotations

import uuid
from typing import Optional

from ninja import Field, Schema

from apps.core.api.pagination import PaginationQuery
from apps.core.api.schemas import StandardResponse

MessageOnly = StandardResponse[None]


class OrganizationScopeQuery(Schema):
    """
    Cible optionnelle d'une opération (rôles, membres, affectations).
    Absent : organisation du contexte (`X-Organization-Id`).
    Usage : `scope: OrganizationScopeQuery = Query(...)`.
    """

    organization_id: Optional[uuid.UUID] = Field(
        None, description="Organisation cible ; défaut = organisation courante."
    )


__all__ = [
    "MessageOnly",
    "OrganizationScopeQuery",
    "PaginationQuery",
]