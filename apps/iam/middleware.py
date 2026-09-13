"""
apps/iam/middleware.py — IAM middlewares.

Three concerns, in declaration order:

1. `CorrelationIdMiddleware` (apps.core.middleware) runs first and sets
   the correlation_id for the whole request.
2. `IAMSessionRevocationMiddleware` — keeps the Django cookie session and
   the IAM `Session` row in lockstep.
3. `UserContextMiddleware` — exposes `current_user_id` to every layer
   without threading `request` through signatures.
4. `OrganizationContextMiddleware` — resolves the active Organization and
   exposes it as `current_organization_id`.

Ordering constraint:
    CorrelationIdMiddleware
    → AuthenticationMiddleware
    → IAMSessionRevocationMiddleware
    → UserContextMiddleware
    → OrganizationContextMiddleware
"""

from __future__ import annotations

import uuid
from typing import Optional

from django.contrib.auth import logout as django_logout
from django.http import HttpRequest, HttpResponse

from apps.core.context import request_context
from apps.iam.auth import session_lifecycle
from apps.iam.models import Membership

# -----------------------------------------------------------------------------
# Session cookie ↔ IAM Session reconciliation
# -----------------------------------------------------------------------------

SESSION_KEY = "iam_session_id"


class IAMSessionRevocationMiddleware:
    """Flush the Django cookie session when the IAM Session row is revoked.

    The API channel enforces revocation at every request via `JWTAuth`. The
    cookie channel (Inertia / admin) would otherwise stay valid until the
    Django session expires. Both channels now converge on
    `session_lifecycle.resolve_active_session`.

    Sessions created outside `AuthService` (e.g. Django admin via
    `ModelBackend`) have no `SESSION_KEY` entry and are left untouched.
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
# User context
# -----------------------------------------------------------------------------

class UserContextMiddleware:
    """Set `current_user_id` for authenticated requests (web / cookie channel).

    The API channel (JWT) does the same from `JWTAuth`.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            with request_context(user_id=user.id):
                return self.get_response(request)
        return self.get_response(request)


# -----------------------------------------------------------------------------
# Organization context
# -----------------------------------------------------------------------------

ACTIVE_ORG_SESSION_KEY = "active_organization_id"


class OrganizationContextMiddleware:
    """Resolve the active Organization and expose it via ContextVar.

    Resolution order:
    1. `request.session["active_organization_id"]` if the user already chose one.
    2. First ACTIVE Membership of the user (default).

    NEVER a security boundary: every endpoint must still call
    `authorize(user, permission, target_organization)` with the Organization
    actually targeted by the request. This middleware only provides a
    navigation default for the web UI.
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
        # 1. Explicit choice from a previous session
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

        # 2. Default: first ACTIVE Membership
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