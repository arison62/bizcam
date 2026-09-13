"""
apps/core/exceptions.py — Business exceptions.

These exceptions are transport-agnostic: a Service can raise them without
knowing if it is called from Django Ninja, an Inertia view, a management
command, or a Huey task (see rule: "Service never knows about HttpResponse").

HTTP status mapping is done exclusively at the API boundary via the
`http_status` attribute and a global exception handler — never scattered
across endpoints.

All exceptions inherit from `BusinessError` and provide a stable `default_code`
slug that frontends can rely on for specific UI behaviours, independent of
the HTTP status or human-readable message.

This list is not exhaustive; additional domain-specific exceptions may be added
as needed.
"""

from __future__ import annotations

from typing import Any, Optional


class BusinessError(Exception):
    """Generic violation of a business rule.

    Default HTTP status: 422 (Unprocessable Entity) — the request is
    syntactically valid but violates domain logic.
    """

    default_message = "Une règle métier a été violée."
    default_code = "business_error"
    http_status = 422

    def __init__(self, message: Optional[str] = None, *, details: Optional[dict[str, Any]] = None):
        self.message = message or self.default_message
        self.details = details or {}
        super().__init__(self.message)


class NotFoundError(BusinessError):
    """Resource not found (or not accessible within the caller's scope).

    Never distinguish between "does not exist" and "exists but out of scope"
    in the response to avoid information leaks (section 4.1)."""

    default_message = "Ressource introuvable."
    default_code = "not_found"
    http_status = 404


class PermissionDeniedError(BusinessError):
    """Authenticated caller lacks the required permission or object-level scope."""

    default_message = "Action non autorisée."
    default_code = "forbidden"
    http_status = 403


class ConflictError(BusinessError):
    """Concurrent state conflict: double confirmation, optimistic lock failure,
    idempotency violation."""

    default_message = "Conflit d'état détecté."
    default_code = "conflict"
    http_status = 409


class ValidationError(BusinessError):
    """Syntactically valid input (validated by Pydantic DTO) but semantically
    invalid according to domain rules (e.g., quantity exceeds available stock).

    To avoid naming collisions with `pydantic.ValidationError` or
    `ninja.errors.ValidationError`, import this as `BusinessValidationError`
    when needed."""

    default_message = "Données invalides."
    default_code = "validation_error"
    http_status = 400


class QuotaExceededError(BusinessError):
    """Subscription plan limit reached (e.g., product count, member count,
    branch count). HTTP 402 (Payment Required) distinct from 403 to allow
    frontends to propose an upgrade rather than a generic error."""

    default_message = "Quota de votre offre dépassé."
    default_code = "quota_exceeded"
    http_status = 402