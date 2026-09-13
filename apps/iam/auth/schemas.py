"""
apps/iam/auth/schemas.py — Input/output schemas for the auth API.

Response envelopes (`StandardResponse`, `PaginatedResponse`) wrap the
domain DTOs below. This module only defines the *domain* payloads.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from ninja import Schema


# -----------------------------------------------------------------------------
# Input
# -----------------------------------------------------------------------------

class LoginIn(Schema):
    identifier: str          # email or phone
    password: str


class RefreshIn(Schema):
    refresh_token: str


# -----------------------------------------------------------------------------
# Output payloads (wrapped in StandardResponse at the router layer)
# -----------------------------------------------------------------------------

class UserOut(Schema):
    id: uuid.UUID
    email: str | None
    full_name: str
    is_superuser: bool


class TokenPairOut(Schema):
    """Returned inside `StandardResponse[TokenPairOut].data`."""
    access_token: str
    refresh_token: str
    session_id: uuid.UUID
    user: UserOut


class AccessOut(Schema):
    """Returned inside `StandardResponse[AccessOut].data`."""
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