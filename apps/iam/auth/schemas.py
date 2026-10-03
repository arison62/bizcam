"""
Schémas de validation (DTO) pour l'API d'authentification[cite: 4].

Les réponses sont encapsulées par le routeur (`StandardResponse`, `PaginatedResponse`). 
Ce module définit uniquement les données métiers internes[cite: 4].
"""

from __future__ import annotations

import uuid
from datetime import datetime

from ninja import Schema


# -----------------------------------------------------------------------------
# Input
# -----------------------------------------------------------------------------

class LoginIn(Schema):
    identifier: str
    password: str


class RefreshIn(Schema):
    refresh_token: str


# -----------------------------------------------------------------------------
# Output
# -----------------------------------------------------------------------------

class UserOut(Schema):
    id: uuid.UUID
    email: str | None
    full_name: str
    is_superuser: bool


class TokenPairOut(Schema):
    access_token: str
    refresh_token: str
    session_id: uuid.UUID
    user: UserOut


class AccessOut(Schema):
    access_token: str


class SessionOut(Schema):
    id: uuid.UUID
    ip_address: str | None
    user_agent: str | None
    device_identifier: str | None
    created_at: datetime
    last_activity_at: datetime
    expires_at: datetime


class RevokedCountOut(Schema):
    revoked: int