# apps/iam/auth/guards.py
"""
Gardes d'authentification Django Ninja partagés par tous les routeurs IAM.

- `jwt_auth`       : utilisateur authentifié (JWT + session Redis).
- `superuser_auth` : idem, restreint aux superutilisateurs (`/platform/*`).
"""

from __future__ import annotations

from ninja.errors import AuthorizationError

from apps.iam.auth.backend import JWTAuth

jwt_auth = JWTAuth()


class SuperuserAuth(JWTAuth):
    """Rejette en 403 tout utilisateur authentifié qui n'est pas superutilisateur."""

    def authenticate(self, request, token: str):
        user = super().authenticate(request, token)
        if user is None:
            return None  # Ninja répond 401
        if not getattr(user, "is_superuser", False):
            raise AuthorizationError(message="Réservé aux administrateurs de la plateforme.")
        return user


superuser_auth = SuperuserAuth()