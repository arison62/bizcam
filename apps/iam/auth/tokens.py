"""
apps/iam/auth/tokens.py — JWT generation and validation.
"""
from __future__ import annotations

import hashlib
import uuid

from ninja_jwt.tokens import AccessToken, RefreshToken


def generate_token_pair(user, session_id: uuid.UUID) -> tuple[str, str]:
    """
    Return (access_token, refresh_token) with `session_id` embedded.
    Lifetimes are automatically handled by settings.NINJA_JWT.
    """
    # 1. Generate refresh token (reads REFRESH_TOKEN_LIFETIME from settings)
    refresh = RefreshToken.for_user(user)
    refresh["session_id"] = str(session_id)

    # 2. Generate access token (reads ACCESS_TOKEN_LIFETIME from settings)
    access = refresh.access_token
    access["session_id"] = str(session_id)

    return str(access), str(refresh)


def decode_access(token: str) -> dict:
    validated = AccessToken(token)
    return dict(validated.payload)


def decode_refresh(token: str) -> dict:
    validated = RefreshToken(token)
    return dict(validated.payload)


def hash_refresh(refresh_token: str) -> str:
    """SHA-256 of the refresh token. Refresh tokens are high-entropy
    strings, not passwords — SHA-256 is safe and fast."""
    return hashlib.sha256(refresh_token.encode()).hexdigest()