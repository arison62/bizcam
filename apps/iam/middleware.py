# apps/iam/middleware.py
"""
Middlewares du domaine IAM.
Gèrent la synchronisation des sessions et l'injection du contexte d'exécution (utilisateur et organisation).
"""

from __future__ import annotations

import logging
import uuid
from typing import Optional

from django.contrib.auth import logout as django_logout
from django.http import HttpRequest, HttpResponse

from apps.core.context import request_context
from apps.iam.auth import session_lifecycle
from apps.iam.models import Membership

logger = logging.getLogger(__name__)

SESSION_KEY = "iam_session_id"
ACTIVE_ORG_SESSION_KEY = "active_organization_id"


# -----------------------------------------------------------------------------
# Réconciliation Session Django (Cookie) ↔ Session IAM (DB)
# -----------------------------------------------------------------------------

class IAMSessionRevocationMiddleware:
    """
    Assure que la session par cookie (Inertia/Admin) est détruite
    si la session en base de données IAM a été révoquée.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            session_id = request.session.get(SESSION_KEY)
            if session_id:
                session = session_lifecycle.resolve_active_session(session_id)
                if session is None:
                    django_logout(request)
                else:
                    request.session_row = session
        return self.get_response(request)


# -----------------------------------------------------------------------------
# Contexte : Utilisateur Courant
# -----------------------------------------------------------------------------

class UserContextMiddleware:
    """Injecte l'ID de l'utilisateur courant dans les variables de contexte (ContextVars)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            with request_context(user_id=user.id):
                return self.get_response(request)
        return self.get_response(request)


# -----------------------------------------------------------------------------
# Contexte : Organisation Courante
# -----------------------------------------------------------------------------

class OrganizationContextMiddleware:
    """
    Résout l'organisation active pour la navigation Web UI et l'injecte dans le contexte.
    Note : Ce n'est pas une barrière de sécurité ; les vérifications d'autorisation
    doivent être faites par les services métier.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        user = getattr(request, "user", None)
        if user is None or not user.is_authenticated:
            return self.get_response(request)

        organization_id = self._resolve(request, user)
        if organization_id is None:
            return self.get_response(request)

        with request_context(organization_id=organization_id):
            return self.get_response(request)

    def _resolve(self, request: HttpRequest, user) -> Optional[uuid.UUID]:
        # 1. Choix explicite stocké en session (si existant et valide)
        stored = request.session.get(ACTIVE_ORG_SESSION_KEY)
        if stored:
            try:
                org_id = uuid.UUID(str(stored))
            except (ValueError, TypeError):
                org_id = None
            if org_id is not None and Membership.objects.filter(
                user=user,
                organization_id=org_id,
                status=Membership.Status.ACTIVE,
            ).exists():
                return org_id
            request.session.pop(ACTIVE_ORG_SESSION_KEY, None)

        # 2. Par défaut : La première organisation dont l'utilisateur est membre actif
        membership = (
            Membership.objects
            .filter(user=user, status=Membership.Status.ACTIVE)
            .order_by("created_at")
            .only("organization_id")
            .first()
        )
        if membership is None:
            return None

        request.session[ACTIVE_ORG_SESSION_KEY] = str(membership.organization_id)
        return membership.organization_id