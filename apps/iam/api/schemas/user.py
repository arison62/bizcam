# apps/iam/api/schemas/user.py
"""
Schémas Django Ninja dédiés à l'utilisateur (§5.3 de la spécification) :
- `UserOut` : représentation légère retournée au login (miroir de `AuthUserDTO`).
- `UserDetailOut` : profil complet retourné par `/me`, `register`, `members` (miroir de `UserDTO`).
- `UpdateProfileIn` : mise à jour partielle du profil (`PATCH /me`).
- `SwitchOrganizationIn` : changement d'organisation courante (`PUT /me/organizations/current`).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from ninja import Field, Schema


class UserOut(Schema):
    """Représentation légère de l'utilisateur authentifié (A1 — miroir de `AuthUserDTO`)."""

    id: uuid.UUID
    email: Optional[str] = None
    full_name: str
    is_superuser: bool


class UserDetailOut(Schema):
    """Profil complet d'un utilisateur (M1, M2, RegisterOut, MemberOut, EmployeeResultOut)."""

    id: uuid.UUID
    email: Optional[str] = None
    phone: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    avatar_file_id: Optional[uuid.UUID] = None
    is_active: bool
    must_change_password: bool = False
    last_login_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


class UpdateProfileIn(Schema):
    """Payload de mise à jour partielle du profil (M2 — `PATCH /me`)."""

    first_name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    last_name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    phone: Optional[str] = Field(default=None, max_length=50)
    avatar_file_id: Optional[uuid.UUID] = None


class SwitchOrganizationIn(Schema):
    """Payload de bascule d'organisation courante (M5 — `PUT /me/organizations/current`)."""

    organization_id: uuid.UUID


__all__ = [
    "SwitchOrganizationIn",
    "UpdateProfileIn",
    "UserDetailOut",
    "UserOut",
]