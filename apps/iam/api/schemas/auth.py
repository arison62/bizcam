# apps/iam/api/schemas/auth.py
"""
Schémas Django Ninja dédiés à l'authentification (Phase P1 — §5.2 de la spécification) :
- A1–A6 : `LoginIn`, `RefreshIn`, `TokenPairOut`, `AccessOut`, `SessionOut`, `RevokedCountOut`
- A7 (`POST /auth/register`) : `RegisterIn`, `RegisterOut`
- A8 (`POST /auth/password/forgot`) : `PasswordForgotIn`
- A9 (`POST /auth/password/reset`) : `PasswordResetIn`
- A10 (`POST /auth/password/change`) : `PasswordChangeIn`
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from ninja import Field, Schema
from pydantic import EmailStr, model_validator

from apps.iam.api.schemas.member import MembershipOut
from apps.iam.api.schemas.organization import OrganizationOut
from apps.iam.api.schemas.role import RoleAssignmentOut
from apps.iam.api.schemas.user import UserDetailOut, UserOut


class LoginIn(Schema):
    """Payload de connexion (A1 — `POST /auth/login`)."""

    identifier: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1)


class RefreshIn(Schema):
    """Payload de renouvellement du jeton d'accès (A2 — `POST /auth/refresh`)."""

    refresh_token: str = Field(min_length=1)


class TokenPairOut(Schema):
    """Paire de jetons JWT et informations de session retournées au login (A1)."""

    access_token: str
    refresh_token: str
    session_id: uuid.UUID
    user: UserOut


class AccessOut(Schema):
    """Nouveau jeton d'accès retourné lors d'un refresh (A2)."""

    access_token: str


class SessionOut(Schema):
    """Représentation d'une session active (A4 — `GET /auth/sessions`)."""

    id: uuid.UUID
    ip_address: Optional[str] = None
    user_agent: Optional[str] = None
    device_identifier: Optional[str] = None
    is_current: bool = False
    created_at: datetime
    last_activity_at: datetime
    expires_at: datetime


class DeviceOut(Schema):
    """Représentation d'un appareil et du nombre de ses sessions actives."""

    id: uuid.UUID
    device_identifier: str
    platform: Optional[str] = None
    last_seen_at: Optional[datetime] = None
    revoked_at: Optional[datetime] = None
    created_at: datetime
    active_sessions: int = 0


class RevokedCountOut(Schema):
    """Nombre de sessions révoquées lors d'un logout global (A6 — `DELETE /auth/sessions`)."""

    revoked: int


class RegisterIn(Schema):
    """
    Payload d'inscription autonome (A7 — `POST /auth/register`).
    Exige au moins `email` ou `phone`. Si `organization_name` est omis, le service
    génère automatiquement « Organisation de {first_name} {last_name} ».
    """

    email: Optional[EmailStr] = None
    phone: Optional[str] = Field(default=None, max_length=50)
    password: str = Field(min_length=8)
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)

    organization_name: Optional[str] = Field(default=None, max_length=255)
    organization_code: Optional[str] = Field(default=None, max_length=100)
    country: str = Field(default="CM", max_length=100)
    currency: str = Field(default="XAF", min_length=3, max_length=3)
    timezone: str = Field(default="Africa/Douala", max_length=50)

    @model_validator(mode="after")
    def check_identifier(self) -> "RegisterIn":
        if not self.email and not self.phone:
            raise ValueError("Au moins un email ou un numéro de téléphone est obligatoire.")
        return self


class RegisterOut(Schema):
    """
    Sortie de l'inscription autonome (A7 — HTTP 201) :
    utilisateur créé + organisation racine + appartenance + affectation `OWNER` (`propagate=True`).
    """

    user: UserDetailOut
    organization: OrganizationOut
    membership: MembershipOut
    role_assignment: RoleAssignmentOut


class PasswordForgotIn(Schema):
    """Payload de demande de réinitialisation de mot de passe (A8 — `POST /auth/password/forgot`)."""

    identifier: str = Field(min_length=3, max_length=255)


class PasswordResetIn(Schema):
    """
    Payload de confirmation de réinitialisation de mot de passe (A9 — `POST /auth/password/reset`).
    Le champ `token` est mappé vers `raw_token` dans `PasswordResetConfirmDTO`.
    """

    token: str = Field(min_length=16)
    new_password: str = Field(min_length=8)


class PasswordChangeIn(Schema):
    """
    Payload de changement de mot de passe par l'utilisateur connecté (A10 — `POST /auth/password/change`).
    `current_session_id` est injecté par le routeur depuis `request.session_row.id`.
    """

    current_password: str = Field(min_length=1)
    new_password: str = Field(min_length=8)
    revoke_other_sessions: bool = True




__all__ = [
    "AccessOut",
    "DeviceOut",
    "LoginIn",
    "PasswordChangeIn",
    "PasswordForgotIn",
    "PasswordResetIn",
    "RefreshIn",
    "RegisterIn",
    "RegisterOut",
    "RevokedCountOut",
    "SessionOut",
    "TokenPairOut",
    "UserOut",
]