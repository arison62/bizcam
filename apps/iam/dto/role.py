# apps/iam/dto/role.py
"""
DTOs Pydantic dédiés aux Rôles (Profils métier), Permissions et Affectations de rôles (`RoleAssignment`).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import List, Optional

from pydantic import Field

from apps.core.dtos import BaseDTO


class PermissionDTO(BaseDTO):
    """DTO canonique représentant une `Permission` atomique."""

    id: uuid.UUID
    code: str
    resource: str
    action: str
    platform_only: bool
    is_active: bool
    description: Optional[str] = None


class RoleDTO(BaseDTO):
    """DTO canonique représentant un `Role` (profil métier)."""

    id: uuid.UUID
    organization_id: Optional[uuid.UUID] = None
    name: str
    description: Optional[str] = None
    rank: int
    is_system: bool
    is_active: bool
    created_by_id: Optional[uuid.UUID] = None
    created_at: datetime
    updated_at: datetime


class RoleDetailDTO(RoleDTO):
    """Rôle accompagné de la liste explicite de ses permissions atomiques."""

    permissions: List[PermissionDTO] = Field(default_factory=list)

    @classmethod
    def from_model(cls, instance) -> Optional["RoleDetailDTO"]:
        if instance is None:
            return None
        perms = instance.permissions.filter(is_active=True).order_by("code")
        return cls(
            id=instance.id,
            organization_id=instance.organization_id,
            name=instance.name,
            description=instance.description,
            rank=instance.rank,
            is_system=instance.is_system,
            is_active=instance.is_active,
            created_by_id=instance.created_by_id,
            created_at=instance.created_at,
            updated_at=instance.updated_at,
            permissions=PermissionDTO.from_queryset(perms),
        )


class RoleAssignmentDTO(BaseDTO):
    """DTO canonique représentant une `RoleAssignment`."""

    id: uuid.UUID
    membership_id: uuid.UUID
    role_id: uuid.UUID
    organization_id: uuid.UUID
    propagate: bool
    created_by_id: Optional[uuid.UUID] = None
    created_at: datetime
    expires_at: Optional[datetime] = None
    revoked_at: Optional[datetime] = None


class CreateRoleDTO(BaseDTO):
    """
    Entrée pour créer un rôle personnalisé (ex: 'Comptable').
    Si `organization_id` est omis, utilise l'organisation courante du contexte (`context.py`).
    """

    organization_id: Optional[uuid.UUID] = None
    name: str = Field(min_length=2, max_length=100)
    description: Optional[str] = None
    rank: int = Field(default=200, ge=1, lt=1000)
    permission_codes: List[str] = Field(min_length=1)

    ip_address: Optional[str] = None
    user_agent: Optional[str] = None


class UpdateRoleDTO(BaseDTO):
    """Entrée pour modifier un rôle personnalisé et/ou ses permissions."""

    organization_id: Optional[uuid.UUID] = None
    name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    description: Optional[str] = None
    rank: Optional[int] = Field(default=None, ge=1, lt=1000)
    permission_codes: Optional[List[str]] = None

    ip_address: Optional[str] = None
    user_agent: Optional[str] = None


class AssignRoleDTO(BaseDTO):
    """
    Entrée pour affecter un rôle à un membre sur une organisation cible.
    `propagate=True` par défaut afin que le rôle couvre automatiquement les sous-organisations
    enfants de l'organisation cible (sauf si `propagate=False` est explicitement demandé).
    """

    membership_id: uuid.UUID
    role_id: uuid.UUID
    organization_id: Optional[uuid.UUID] = None
    propagate: bool = True
    expires_at: Optional[datetime] = None

    ip_address: Optional[str] = None
    user_agent: Optional[str] = None


class UpdateAssignmentDTO(BaseDTO):
    """Entrée pour mettre à jour une affectation (révocation + recréation atomique)."""

    role_id: Optional[uuid.UUID] = None
    organization_id: Optional[uuid.UUID] = None
    propagate: Optional[bool] = None
    expires_at: Optional[datetime] = None

    ip_address: Optional[str] = None
    user_agent: Optional[str] = None