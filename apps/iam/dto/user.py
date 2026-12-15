# apps/iam/dto/user.py
"""
DTOs Pydantic dédiés aux Utilisateurs, à l'inscription autonome (`register`),
à la création d'employés (`create_employee`), au profil et aux mots de passe.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import List, Optional

from pydantic import EmailStr, Field, model_validator

from apps.core.dtos import BaseDTO
from apps.iam.dto.membership import MembershipDTO
from apps.iam.dto.organization import OrganizationDTO
from apps.iam.dto.role import RoleAssignmentDTO


class UserDTO(BaseDTO):
    """DTO canonique représentant un `User`."""

    id: uuid.UUID
    email: Optional[str] = None
    phone: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    avatar_file_id: Optional[uuid.UUID] = None
    is_active: bool
    last_login_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


class SecurityMetadataDTO(BaseDTO):
    """Métadonnées typées pour `SecurityEvent.metadata` (remplace les dicts)."""

    sessions_revoked: int = 0
    via_reset_token: bool = False
    reason: Optional[str] = None
    target_organization_id: Optional[uuid.UUID] = None
    permission_code: Optional[str] = None


class RegisterDTO(BaseDTO):
    """Entrée pour l'inscription autonome (crée le User + son Organisation racine par défaut)."""

    email: Optional[EmailStr] = None
    phone: Optional[str] = Field(default=None, max_length=50)
    password: str = Field(min_length=8, repr=False)
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)

    organization_name: Optional[str] = Field(default=None, max_length=255)
    organization_code: Optional[str] = Field(default=None, max_length=100)
    country: str = Field(default="CM", max_length=100)
    currency: str = Field(default="XAF", min_length=3, max_length=3)
    timezone: str = Field(default="Africa/Douala", max_length=50)

    ip_address: Optional[str] = None
    user_agent: Optional[str] = None

    @model_validator(mode="after")
    def check_identifier(self) -> "RegisterDTO":
        if not self.email and not self.phone:
            raise ValueError("Au moins un email ou un numéro de téléphone est obligatoire.")
        return self

    @property
    def default_org_name(self) -> str:
        if self.organization_name:
            return self.organization_name
        return f"Organisation de {self.first_name} {self.last_name}".strip()


class RegisterResultDTO(BaseDTO):
    """Sortie de `UserService.register` (réutilisée comme payload Outbox et Audit)."""

    user: UserDTO
    organization: OrganizationDTO
    membership: MembershipDTO
    role_assignment: RoleAssignmentDTO


class CreateEmployeeDTO(BaseDTO):
    """
    Entrée pour la création d'un employé par un employeur.
    - `organization_id` est optionnel : s'il est omis, l'organisation courante du contexte (`context.py`)
      est utilisée. S'il cible une sous-organisation enfant, les droits de l'employé seront
      strictement cantonnés à cette sous-organisation (et ses descendants si `propagate=True`).
    - `role_ids` contient le(s) rôle(s) métier existant(s) (ex: Comptable, Caissier) à lui affecter.
    """

    organization_id: Optional[uuid.UUID] = None
    email: Optional[EmailStr] = None
    phone: Optional[str] = Field(default=None, max_length=50)
    password: str = Field(min_length=8, repr=False)
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)

    role_ids: List[uuid.UUID] = Field(min_length=1)
    propagate: bool = True
    expires_at: Optional[datetime] = None

    ip_address: Optional[str] = None
    user_agent: Optional[str] = None

    @model_validator(mode="after")
    def check_identifier(self) -> "CreateEmployeeDTO":
        if not self.email and not self.phone:
            raise ValueError("Au moins un email ou un numéro de téléphone est obligatoire.")
        return self


class EmployeeResultDTO(BaseDTO):
    """Sortie de `UserService.create_employee` et `invite_member` (réutilisée pour Outbox et Audit)."""

    user: UserDTO
    membership: MembershipDTO
    role_assignments: List[RoleAssignmentDTO]


class ActivateUserDTO(BaseDTO):
    user_id: uuid.UUID
    organization_id: Optional[uuid.UUID] = None
    ip_address: Optional[str] = None
    user_agent: Optional[str] = None


class UpdateUserDTO(BaseDTO):
    first_name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    last_name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    phone: Optional[str] = Field(default=None, max_length=50)
    avatar_file_id: Optional[uuid.UUID] = None
    ip_address: Optional[str] = None
    user_agent: Optional[str] = None


class ChangePasswordDTO(BaseDTO):
    current_password: str = Field(repr=False)
    new_password: str = Field(min_length=8, repr=False)
    revoke_other_sessions: bool = True
    current_session_id: Optional[uuid.UUID] = None
    ip_address: Optional[str] = None
    user_agent: Optional[str] = None


class PasswordResetRequestDTO(BaseDTO):
    identifier: str = Field(min_length=3, max_length=255)
    ip_address: Optional[str] = None
    user_agent: Optional[str] = None


class PasswordResetConfirmDTO(BaseDTO):
    raw_token: str = Field(min_length=16, repr=False)
    new_password: str = Field(min_length=8, repr=False)
    ip_address: Optional[str] = None
    user_agent: Optional[str] = None