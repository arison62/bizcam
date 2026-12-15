# apps/iam/api/schemas/permission.py
"""
Schémas Django Ninja dédiés aux permissions, à la vérification d'autorisation
et à l'administration plateforme (§5.5 de la spécification).
"""

from __future__ import annotations

import uuid
from typing import List, Optional

from ninja import Field, Schema


class PermissionOut(Schema):
    """Représentation d'une permission atomique (P1, PL1, RoleDetailOut)."""

    id: uuid.UUID
    code: str
    resource: str
    action: str
    platform_only: bool
    is_active: bool
    description: Optional[str] = None


class CheckPermissionIn(Schema):
    """Payload de test silencieux d'une permission sur une organisation cible (P2)."""

    permission_code: str = Field(min_length=3, max_length=150)
    organization_id: Optional[uuid.UUID] = None


class CheckPermissionOut(Schema):
    """Résultat du test d'autorisation (P2)."""

    permission_code: str
    organization_id: Optional[uuid.UUID] = None
    allowed: bool


class SyncReportOut(Schema):
    """Rapport de synchronisation du registre de permissions (PL2)."""

    created: List[str] = Field(default_factory=list)
    updated: List[str] = Field(default_factory=list)
    unchanged: List[str] = Field(default_factory=list)
    orphans: List[str] = Field(default_factory=list)
    dry_run: bool


__all__ = [
    "CheckPermissionIn",
    "CheckPermissionOut",
    "PermissionOut",
    "SyncReportOut",
]