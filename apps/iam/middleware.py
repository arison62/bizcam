# apps/iam/middleware.py
"""
Middlewares IAM & Contexte d'Organisation (alignés sur `django.contrib.sessions` et `build_error_response` — T17) :

1. `IAMSessionMiddleware` :
   - Valide le jeton JWT Bearer (via `decode_access`, claims `sid` ou `session_id`) ou la session Django.
   - Ignore les en-têtes Bearer obsolètes sur les routes publiques d'authentification (`PUBLIC_AUTH_PATHS`).
   - Résout la session une seule fois via `session_lifecycle.resolve_session(session_id)` et attache
     `request.session_row = resolved` (sans jamais écraser `request.session` sur un appel API Bearer).
   - Injecte `user_id`, `session_id` (UUID), `ip_address` et `user_agent` dans `apps.core.context`.

2. `UserContextMiddleware` :
   - Positionne `user_id` dans `request_context` s'il n'est pas déjà défini par `IAMSessionMiddleware`.

3. `OrganizationContextMiddleware` :
   - Vérifie l'en-tête `X-Organization-Id` (400 `invalid_organization_header`, 403 `organization_access_denied`).
   - Résout l'organisation par défaut si aucun en-tête n'est fourni et n'écrit dans `request.session`
     que pour les requêtes Web/cookie (évitant d'émettre un cookie `sessionid` parasite sur les appels Bearer).
   - Renvoie systématiquement `X-Organization-Id` dans les en-têtes de réponse.
"""

from __future__ import annotations

import logging
import uuid
from typing import Optional

from django.contrib.auth import logout as django_logout
from django.http import HttpRequest, HttpResponse

from apps.core.api.errors import build_error_response
from apps.core.context import get_current_organization_id, get_current_user_id, request_context
from apps.iam.auth import session_lifecycle
from apps.iam.auth.session_cache import session_cache
from apps.iam.auth.tokens import decode_access
from apps.iam.models.user import User
from apps.iam.services.organization import OrganizationService

logger = logging.getLogger("app.iam.middleware")

ORGANIZATION_HEADER = "X-Organization-Id"
SESSION_ORG_KEY = "current_organization_id"
SESSION_IAM_ID_KEY = "iam_session_id"

# Routes publiques (`auth=None`) : un Bearer expiré envoyé par erreur ne doit pas les bloquer en 401.
PUBLIC_AUTH_PATHS = frozenset(
    {
        "/api/v1/auth/login",
        "/api/v1/auth/refresh",
        "/api/v1/auth/register",
        "/api/v1/auth/password/forgot",
        "/api/v1/auth/password/reset",
    }
)


def _extract_client_ip(request: HttpRequest) -> Optional[str]:
    forwarded_for = request.headers.get("X-Forwarded-For")
    if forwarded_for:
        return forwarded_for.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


class IAMSessionMiddleware:
    """
    Valide le jeton JWT Bearer ou la session Django, résout la session via `django.contrib.sessions`
    (`session_lifecycle.resolve_session`) et initialise `request_context`.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        ip_address = _extract_client_ip(request)
        user_agent = request.headers.get("User-Agent")

        session_id: Optional[uuid.UUID] = None
        user_id: Optional[uuid.UUID] = None
        request.session_row = None  # type: ignore[attr-defined]

        normalized_path = request.path.rstrip("/")
        is_public_auth = normalized_path in PUBLIC_AUTH_PATHS

        # 1. Authentification JWT Bearer (ignorée sur les routes publiques auth=None)
        auth_header = request.headers.get("Authorization", "")
        has_bearer = auth_header.startswith("Bearer ") and not is_public_auth
        if has_bearer:
            token = auth_header.removeprefix("Bearer ").strip()
            try:
                payload = decode_access(token)
                raw_sid = payload.get("sid") or payload.get("session_id")
                session_id = uuid.UUID(str(raw_sid))
            except Exception:
                return build_error_response(
                    request=request,
                    status=401,
                    error_type="invalid_token",
                    message="Jeton d'accès invalide ou expiré.",
                )

        # 2. Fallback Session Django (Django Admin / Inertia)
        if not has_bearer and not is_public_auth and hasattr(request, "session"):
            raw_sid = request.session.get(SESSION_IAM_ID_KEY) or request.session.session_key
            if raw_sid:
                try:
                    session_id = uuid.UUID(str(raw_sid))
                except ValueError:
                    # Clé de session native Django Admin base-36 (non-UUID) : on ne bloque pas /admin/
                    session_id = None

        # 3. Résolution via `django.contrib.sessions` (1 seul `store.load()`)
        if session_id is not None:
            resolved = session_lifecycle.resolve_session(session_id)
            if resolved is None:
                if not has_bearer and hasattr(request, "session") and SESSION_IAM_ID_KEY in request.session:
                    django_logout(request)
                if has_bearer or request.path.startswith("/api/"):
                    return build_error_response(
                        request=request,
                        status=401,
                        error_type="session_revoked",
                        message="Votre session a expiré ou a été révoquée.",
                    )
                session_id = None
            else:
                request.session_row = resolved  # type: ignore[attr-defined]
                user_id = resolved.user_id

        # 4. Cohabitation avec l'utilisateur Django standard (Django Admin)
        if user_id is None and not is_public_auth:
            django_user = getattr(request, "user", None)
            if django_user is not None and getattr(django_user, "is_authenticated", False):
                user_id = django_user.id

        with request_context(
            user_id=user_id,
            session_id=session_id,
            ip_address=ip_address,
            user_agent=user_agent,
        ):
            return self.get_response(request)


class UserContextMiddleware:
    """
    Positionne `current_user_id` dans `apps.core.context` s'il n'est pas déjà défini
    par `IAMSessionMiddleware`.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if get_current_user_id() is not None:
            return self.get_response(request)

        session_row = getattr(request, "session_row", None)
        if session_row is not None:
            with request_context(user_id=session_row.user_id):
                return self.get_response(request)

        user = getattr(request, "user", None)
        if user is not None and getattr(user, "is_authenticated", False):
            with request_context(user_id=user.id):
                return self.get_response(request)

        return self.get_response(request)


class OrganizationContextMiddleware:
    """
    Résout, sécurise et synchronise l'organisation active (`X-Organization-Id`).
    Bloque immédiatement (403) toute tentative de falsification de l'en-tête `X-Organization-Id`
    en renvoyant l'enveloppe standardisée `ErrorResponse`.
    """

    def __init__(self, get_response):
        self.get_response = get_response
        self._org_service = OrganizationService()

    def __call__(self, request: HttpRequest) -> HttpResponse:
        user = self._resolve_authenticated_user(request)
        if user is None:
            response = self.get_response(request)
            ctx_org_id = getattr(request, "organization_id", None) or get_current_organization_id()
            if ctx_org_id is not None:
                response[ORGANIZATION_HEADER] = str(ctx_org_id)
            return response

        has_bearer = request.headers.get("Authorization", "").startswith("Bearer ")
        resolved_org_id: Optional[uuid.UUID] = None
        header_val = request.headers.get(ORGANIZATION_HEADER)

        # Cas 1 : Le client envoie explicitement X-Organization-Id
        if header_val:
            try:
                header_org_id = uuid.UUID(header_val.strip())
            except ValueError:
                return build_error_response(
                    request=request,
                    status=400,
                    error_type="invalid_organization_header",
                    message="Format de l'en-tête X-Organization-Id invalide.",
                )

            if not self._org_service.can_access_organization_id(
                user=user, organization_id=header_org_id
            ):
                logger.warning(
                    "Tentative d'accès non autorisé à l'organisation %s par l'utilisateur %s",
                    header_org_id,
                    user.id,
                )
                return build_error_response(
                    request=request,
                    status=403,
                    error_type="organization_access_denied",
                    message="Vous n'avez pas accès à cette organisation.",
                )

            resolved_org_id = header_org_id

        # Cas 2 : Aucun header fourni (Session Django ou 1re connexion)
        else:
            if not has_bearer and hasattr(request, "session"):
                session_val = request.session.get(SESSION_ORG_KEY)
                if session_val:
                    try:
                        candidate = uuid.UUID(str(session_val))
                        if self._org_service.can_access_organization_id(
                            user=user, organization_id=candidate
                        ):
                            resolved_org_id = candidate
                    except ValueError:
                        request.session.pop(SESSION_ORG_KEY, None)

            if resolved_org_id is None:
                resolved_org_id = self._org_service.resolve_default_organization_id(user=user)

        # Synchronisation du cache d'organisation active uniquement en cas de changement
        cached_org_id = session_cache.get_user_active_organization_id(user.id)
        if resolved_org_id != cached_org_id:
            session_cache.set_user_active_organization_id(
                user_id=user.id,
                organization_id=resolved_org_id,
            )

        # Ne touche à `request.session` que pour les requêtes Web/cookie (jamais sur Bearer API)
        if not has_bearer and hasattr(request, "session"):
            if resolved_org_id is None:
                request.session.pop(SESSION_ORG_KEY, None)
            elif request.session.get(SESSION_ORG_KEY) != str(resolved_org_id):
                request.session[SESSION_ORG_KEY] = str(resolved_org_id)

        request.organization_id = resolved_org_id  # type: ignore[attr-defined]

        with request_context(organization_id=resolved_org_id):
            response = self.get_response(request)
            final_org_id = get_current_organization_id() or resolved_org_id
            if final_org_id is not None:
                response[ORGANIZATION_HEADER] = str(final_org_id)
            return response

    @staticmethod
    def _resolve_authenticated_user(request: HttpRequest) -> Optional[User]:
        session_row = getattr(request, "session_row", None)
        if session_row is not None:
            return session_row.user

        user = getattr(request, "user", None)
        if user is not None and getattr(user, "is_authenticated", False) and user.is_active:
            return user

        return None