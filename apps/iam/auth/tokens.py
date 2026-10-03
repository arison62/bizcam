"""
Génération et validation des jetons JWT[cite: 7].
"""
from __future__ import annotations

import hashlib
import uuid

from ninja_jwt.tokens import AccessToken, RefreshToken


def generate_token_pair(user, session_id: uuid.UUID) -> tuple[str, str]:
    """
    Génère les jetons (access/refresh) en y injectant le `session_id`[cite: 7].
    Les durées de vie sont gérées via `settings.NINJA_JWT`[cite: 7].
    """
    refresh = RefreshToken.for_user(user)
    refresh["session_id"] = str(session_id)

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
    """
    Hache le refresh token en SHA-256[cite: 7].
    Puisque ces jetons ont une forte entropie, un hachage asymétrique complexe est inutile[cite: 7].
    """
    return hashlib.sha256(refresh_token.encode()).hexdigest()