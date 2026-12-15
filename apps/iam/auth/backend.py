# apps/iam/auth/backend.py
"""
Authentification Bearer JWT Django Ninja appuyée sur `django.contrib.sessions` (`ResolvedSession`).
Réutilise `request.session_row` déjà validé par `IAMSessionMiddleware` afin d'éviter
tout double décodage JWT ou double appel à `resolve_session`.
"""

from __future__ import annotations

from typing import Optional

from django.http import HttpRequest
from ninja.security import HttpBearer

from apps.iam.auth import session_lifecycle
from apps.iam.auth.tokens import decode_access
from apps.iam.models.user import User


class JWTAuth(HttpBearer):
    """Authentification Bearer stricte appuyée sur `django_session`."""

    def authenticate(self, request: HttpRequest, token: str) -> Optional[User]:
        resolved = getattr(request, "session_row", None)
        if resolved is not None:
            return resolved.user

        try:
            payload = decode_access(token)
            raw_sid = payload.get("sid")
            resolved = session_lifecycle.resolve_session(raw_sid)
        except Exception:
            return None

        if resolved is None:
            return None

        request.session_row = resolved
        return resolved.user