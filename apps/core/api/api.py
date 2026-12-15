# apps/core/api/api.py
"""
Configuration globale de l'API Django Ninja.
Gère le point d'entrée principal et la capture centralisée des exceptions
pour garantir des réponses d'erreur uniformes.
"""

from __future__ import annotations

import logging

from django.conf import settings
from django.http import Http404
from ninja import NinjaAPI
from ninja.errors import (
    AuthenticationError,
    AuthorizationError,
    HttpError,
    ValidationError as NinjaValidationError,
)

from apps.core.api.errors import build_error_payload
from apps.core.api.router import BizcamAPIBaseRouter
from apps.core.api.schemas import ErrorDetail
from apps.core.context import get_current_correlation_id
from apps.core.exceptions import BusinessError

logger = logging.getLogger(__name__)


api = NinjaAPI(
    title="BizCam API",
    version="1.0.0",
    description="BizCam — Plateforme modulaire de gestion SaaS.",
    docs_url="/docs" if settings.DEBUG else None,
    openapi_url="/openapi.json" if settings.DEBUG else None,
    default_router=BizcamAPIBaseRouter(),
)


def _respond(request, status: int, error_type: str, message: str, details=None):
    return api.create_response(
        request,
        build_error_payload(status, error_type, message, details),
        status=status,
    )


# -- Exceptions métier --------------------------------------------------------

@api.exception_handler(BusinessError)
def handle_business_error(request, exc: BusinessError):
    """Intercepte les erreurs métier agnostiques et les convertit en erreurs HTTP."""
    details = None
    if exc.details:
        details = []
        for key, value in exc.details.items():
            if isinstance(value, (list, tuple, set)):
                for item in value:
                    details.append(ErrorDetail(field=str(key), issue=str(item)))
            else:
                details.append(ErrorDetail(field=str(key), issue=str(value)))
    return _respond(request, exc.http_status, type(exc).__name__, exc.message, details)


# -- Exceptions Django Ninja --------------------------------------------------

@api.exception_handler(NinjaValidationError)
def handle_validation_error(request, exc: NinjaValidationError):
    details = [
        ErrorDetail(
            field=".".join(str(p) for p in err.get("loc", ())) or None,
            issue=err.get("msg", "Valeur invalide."),
        )
        for err in exc.errors
    ]
    return _respond(request, 422, "ValidationError", "Payload de requête invalide.", details)


@api.exception_handler(AuthenticationError)
def handle_authentication_error(request, exc: AuthenticationError):
    return _respond(request, 401, "AuthenticationError", str(exc) or "Authentification requise.")


@api.exception_handler(AuthorizationError)
def handle_authorization_error(request, exc: AuthorizationError):
    return _respond(request, 403, "AuthorizationError", str(exc) or "Accès refusé.")


@api.exception_handler(Http404)
def handle_not_found(request, exc: Http404):
    return _respond(request, 404, "NotFound", "Ressource introuvable.")


@api.exception_handler(HttpError)
def handle_http_error(request, exc: HttpError):
    return _respond(request, exc.status_code, "HttpError", str(exc))


# -- Fallback (erreurs inattendues) -------------------------------------------

@api.exception_handler(Exception)
def handle_unexpected_error(request, exc: Exception):
    """Capture les erreurs fatales 500 et sécurise le retour selon l'environnement."""
    logger.exception(
        "Exception non gérée sur %s (correlation_id=%s)",
        request.path,
        get_current_correlation_id(),
    )
    message = str(exc) if settings.DEBUG else "Erreur interne du serveur."
    return _respond(request, 500, "InternalError", message)