"""
Classes d'authentification pour Django Ninja[cite: 2].

Implémente une authentification stricte par jeton Bearer.
La validation de l'état de la session (actif/révoqué) est déléguée 
à `resolve_active_session` pour profiter de la couche de cache[cite: 2].
"""

from __future__ import annotations

from ninja.security import HttpBearer

from apps.iam.auth import session_lifecycle
from apps.iam.auth.tokens import decode_access


class JWTAuth(HttpBearer):
    """
    Authentification Bearer stricte. 
    Rejette avec une erreur 401 si le jeton est manquant, invalide ou si la session est révoquée[cite: 2].
    """

    def authenticate(self, request, token: str):
        try:
            payload = decode_access(token)
        except Exception:
            # Jeton malformé, expiré ou signature invalide (Ninja renvoie 401)[cite: 2]
            return None

        session_id = payload.get("session_id")
        if not session_id:
            # Cas théoriquement impossible avec des jetons valides[cite: 2]
            return None

        # Vérifie en cache/DB si la session est toujours active[cite: 2]
        session = session_lifecycle.resolve_active_session(session_id)
        if session is None:
            return None

        # Attache la session à la requête pour un usage ultérieur (ex: mise à jour de l'activité)[cite: 2]
        request.session_row = session
        return session.user