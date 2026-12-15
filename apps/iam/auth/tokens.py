# apps/iam/auth/tokens.py
"""
Utilitaires JWT (`ninja_jwt`) et hachage SHA-256 du refresh token.
Injecte `sid` (32 caractères hexadécimaux pour `django_session`) et `session_id` (UUID)
dans les claims des jetons Access et Refresh.
"""

from __future__ import annotations

import hashlib
import uuid
from typing import Any

from ninja_jwt.tokens import AccessToken, RefreshToken


def hash_refresh(raw_token: str) -> str:
    """Calcule l'empreinte SHA-256 d'un refresh token."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_access_token(user, session_id: str | uuid.UUID) -> str:
    """Génère uniquement un access token JWT lié à `sid` (utilisé lors du refresh)."""
    sid_uuid = uuid.UUID(str(session_id))
    access = AccessToken.for_user(user)
    access["sid"] = sid_uuid.hex
    access["session_id"] = str(sid_uuid)
    return str(access)


def generate_token_pair(user, session_id: str | uuid.UUID) -> tuple[str, str]:
    """
    Génère une paire `(access_token, refresh_token)` liée à la clé de session `sid`.
    Inclut à la fois `sid` (32 hex) et `session_id` (UUID canonique) pour la compatibilité.
    """
    sid_uuid = uuid.UUID(str(session_id))
    sid_hex = sid_uuid.hex

    refresh = RefreshToken.for_user(user)
    refresh["sid"] = sid_hex
    refresh["session_id"] = str(sid_uuid)

    access = refresh.access_token
    access["sid"] = sid_hex
    access["session_id"] = str(sid_uuid)

    return str(access), str(refresh)


def decode_access(raw_token: str) -> dict[str, Any]:
    """Valide et décode un jeton d'accès JWT."""
    token = AccessToken(raw_token)
    return dict(token.payload)


def decode_refresh(raw_token: str) -> dict[str, Any]:
    """Valide et décode un jeton de rafraîchissement JWT."""
    token = RefreshToken(raw_token)
    return dict(token.payload)