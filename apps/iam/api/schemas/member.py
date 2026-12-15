# apps/iam/api/schemas/member.py
"""
Schémas Django Ninja dédiés aux membres et invitations (§5.6 de la spécification) :
- `MembershipOut` : appartenance à un tenant (M6, M7, MB4, RegisterOut, EmployeeResultOut).
- `MemberOut` : `MembershipOut` enrichi avec `user: UserDetailOut` (MB1 — T4).
- `CreateEmployeeIn` : création d'employé par l'employeur avec `propagate: bool = False` (MB2 — T13).
- `InviteMemberIn` : invitation d'un utilisateur existant par `identifier` avec `propagate: bool = False` (MB3 — T5, T13).
- `EmployeeResultOut` : résultat complet de création d'employé ou d'invitation (MB2, MB3).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import List, Optional

from ninja import Field, Schema
from pydantic import EmailStr, model_validator

from apps.iam.api.schemas.role import RoleAssignmentOut
from apps.iam.api.schemas.user import UserDetailOut
from apps.iam.models.membership import Membership


class MembershipOut(Schema):
    """Représentation d'une appartenance à un tenant (M6, M7, MB4, RegisterOut, EmployeeResultOut)."""

    id: uuid.UUID
    organization_id: uuid.UUID
    user_id: uuid.UUID
    status: Membership.Status
    invited_at: datetime
    activated_at: Optional[datetime] = None
    revoked_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


class MemberOut(MembershipOut):
    """Membre d'organisation enrichi avec le détail de l'utilisateur (MB1 — T4)."""

    user: UserDetailOut


class CreateEmployeeIn(Schema):
    """
    Payload de création d'un compte employé (MB2 — `POST /members`).
    `propagate` vaut `False` par défaut (T13).
    """

    email: Optional[EmailStr] = None
    phone: Optional[str] = Field(default=None, max_length=50)
    password: str = Field(min_length=8)
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    role_ids: List[uuid.UUID] = Field(min_length=1)
    propagate: bool = False
    expires_at: Optional[datetime] = None

    @model_validator(mode="after")
    def check_identifier(self) -> "CreateEmployeeIn":
        if not self.email and not self.phone:
            raise ValueError("Au moins un email ou un numéro de téléphone est obligatoire.")
        return self


class InviteMemberIn(Schema):
    """
    Payload d'invitation d'un utilisateur existant par `identifier` (email ou téléphone)
    (MB3 — `POST /members/invitations`, T5 & T13).
    """

    identifier: str = Field(min_length=3, max_length=255)
    role_ids: List[uuid.UUID] = Field(min_length=1)
    propagate: bool = False
    expires_at: Optional[datetime] = None


class EmployeeResultOut(Schema):
    """Sortie de création d'employé ou d'invitation (MB2, MB3)."""

    user: UserDetailOut
    membership: MembershipOut
    role_assignments: List[RoleAssignmentOut]


__all__ = [
    "CreateEmployeeIn",
    "EmployeeResultOut",
    "InviteMemberIn",
    "MemberOut",
    "MembershipOut",
]