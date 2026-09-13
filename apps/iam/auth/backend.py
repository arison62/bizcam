"""
apps/iam/auth/backend.py — Ninja authentication classes.

Strict Bearer auth. Delegates the "is this session still valid?" question 
to `resolve_active_session` (which handles the cache-aside logic).
"""

from __future__ import annotations

from ninja.security import HttpBearer

from apps.iam.auth import session_lifecycle
from apps.iam.auth.tokens import decode_access


class JWTAuth(HttpBearer):
    """
    Strict Bearer auth. 
    Rejects with 401 if the token is missing, invalid, or session revoked.
    """

    def authenticate(self, request, token: str):
        try:
            payload = decode_access(token)
        except Exception:
            # Token is malformed, expired, or invalid signature -> Ninja returns 401
            return None

        session_id = payload.get("session_id")
        if not session_id:
            # Token is valid but doesn't contain a session_id (should not happen)
            return None

        # Check cache/DB if the session is still active and not revoked
        session = session_lifecycle.resolve_active_session(session_id)
        if session is None:
            # Session revoked, expired, or user inactive -> Ninja returns 401
            return None

        # Attach the session row to the request for downstream use (e.g., touch activity)
        request.session_row = session
        return session.user