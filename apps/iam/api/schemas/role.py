# apps/iam/api/schemas/role.py
"""
Schémas Django Ninja dédiés aux rôles et aux affectations de rôles (§5.5 de la spécification) :
- `RoleOut`, `RoleDetailOut`, `CreateRoleIn`, `UpdateRoleIn`
- `RoleAssignmentOut`, `AssignRoleIn` (`propagate: bool = False`), `UpdateAssignmentIn` (`clear_expires_at: bool = False`).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import List, Optional

from ninja import Field, Schema
from pydantic import model_validator

from apps.iam.api.schemas.permission import PermissionOut


class RoleOut(Schema):
    """Représentation synthétique d'un rôle métier ou système (R1, R5)."""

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


class RoleDetailOut(RoleOut):
    """Rôle accompagné de ses permissions atomiques actives triées par code (R2–R4)."""

    permissions: List[PermissionOut] = Field(default_factory=list)


class CreateRoleIn(Schema):
    """Payload de création d'un rôle personnalisé (R2 — `POST /roles`)."""

    name: str = Field(min_length=2, max_length=100)
    description: Optional[str] = None
    rank: int = Field(default=200, ge=1, le=999)
    permission_codes: List[str] = Field(min_length=1)


class UpdateRoleIn(Schema):
    """Payload de modification partielle d'un rôle personnalisé (R4 — `PATCH /roles/{id}`)."""

    name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    description: Optional[str] = None
    rank: Optional[int] = Field(default=None, ge=1, le=999)
    permission_codes: Optional[List[str]] = None


class RoleAssignmentOut(Schema):
    """Représentation d'une affectation de rôle (RA1–RA4, RegisterOut, EmployeeResultOut)."""

    id: uuid.UUID
    membership_id: uuid.UUID
    role_id: uuid.UUID
    organization_id: uuid.UUID
    propagate: bool
    created_by_id: Optional[uuid.UUID] = None
    created_at: datetime
    expires_at: Optional[datetime] = None
    revoked_at: Optional[datetime] = None


class AssignRoleIn(Schema):
    """
    Payload d'affectation d'un rôle à un membre (RA1 — `POST /role-assignments`).
    `propagate` vaut `False` par défaut (§3.5 & T13).
    """

    membership_id: uuid.UUID
    role_id: uuid.UUID
    propagate: bool = False
    expires_at: Optional[datetime] = None


class UpdateAssignmentIn(Schema):
    """
    Payload de remplacement d'une affectation de rôle (RA2 — `PATCH /role-assignments/{id}`).
    Pour supprimer la date d'expiration, envoyer `clear_expires_at=True`.
    """

    role_id: Optional[uuid.UUID] = None
    organization_id: Optional[uuid.UUID] = None
    propagate: Optional[bool] = None
    expires_at: Optional[datetime] = None
    clear_expires_at: bool = False

    @model_validator(mode="after")
    def validate_expires_at_exclusivity(self) -> "UpdateAssignmentIn":
        if self.clear_expires_at and self.expires_at is not None:
            raise ValueError(
                "Impossible de renseigner 'expires_at' lorsque 'clear_expires_at' vaut True."
            )
        return self


__all__ = [
    "AssignRoleIn",
    "CreateRoleIn",
    "RoleAssignmentOut",
    "RoleDetailOut",
    "RoleOut",
    "UpdateAssignmentIn",
    "UpdateRoleIn",
]