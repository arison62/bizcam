"""
apps/core/api/api.py — NinjaAPI with harmonized responses.

Each exception class has a dedicated handler. The fallback catches only
truly unexpected errors.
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

from apps.core.api.router import BizcamAPIBaseRouter
from apps.core.api.schemas import (
    ErrorDetail,
    ErrorPayload,
    ErrorResponse,
    MetaSchema,
)
from apps.core.context import get_current_correlation_id
from apps.core.exceptions import BusinessError

logger = logging.getLogger(__name__)


api = NinjaAPI(
    title="BizCam API",
    version="1.0.0",
    description="BizCam — modular business platform API.",
    docs_url="/docs" if settings.DEBUG else None,
    openapi_url="/openapi.json" if settings.DEBUG else None,
    default_router=BizcamAPIBaseRouter()
)


# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------

def _meta() -> MetaSchema:
    return MetaSchema(request_id=str(get_current_correlation_id()))


def _error(
    status: int,
    error_type: str,
    message: str,
    details: list[ErrorDetail] | None = None,
) -> ErrorResponse:
    return ErrorResponse(
        status_code=status,
        message=message,
        error=ErrorPayload(type=error_type, details=details),
        metadata=_meta(),
    )


# -----------------------------------------------------------------------------
# Business errors
# -----------------------------------------------------------------------------

@api.exception_handler(BusinessError)
def handle_business_error(request, exc: BusinessError):
    details = None
    if exc.details:
        details = [
            ErrorDetail(field=str(key), issue=str(value))
            for key, value in exc.details.items()
        ]
    return api.create_response(
        request,
        _error(exc.http_status, type(exc).__name__, exc.message, details),
        status=exc.http_status,
    )


# -----------------------------------------------------------------------------
# Ninja built-ins
# -----------------------------------------------------------------------------

@api.exception_handler(NinjaValidationError)
def handle_validation_error(request, exc: NinjaValidationError):
    details = [
        ErrorDetail(
            field=".".join(str(p) for p in err.get("loc", ())) or None,
            issue=err.get("msg", "Invalid value."),
        )
        for err in exc.errors
    ]
    return api.create_response(
        request,
        _error(422, "ValidationError", "Invalid request payload.", details),
        status=422,
    )


@api.exception_handler(AuthenticationError)
def handle_authentication_error(request, exc: AuthenticationError):
    return api.create_response(
        request,
        _error(401, "AuthenticationError", str(exc) or "Authentication required."),
        status=401,
    )


@api.exception_handler(AuthorizationError)
def handle_authorization_error(request, exc: AuthorizationError):
    return api.create_response(
        request,
        _error(403, "AuthorizationError", str(exc) or "Permission denied."),
        status=403,
    )


@api.exception_handler(Http404)
def handle_not_found(request, exc: Http404):
    return api.create_response(
        request,
        _error(404, "NotFound", "Resource not found."),
        status=404,
    )


@api.exception_handler(HttpError)
def handle_http_error(request, exc: HttpError):
    return api.create_response(
        request,
        _error(exc.status_code, "HttpError", str(exc)),
        status=exc.status_code,
    )


# -----------------------------------------------------------------------------
# Fallback
# -----------------------------------------------------------------------------

@api.exception_handler(Exception)
def handle_unexpected_error(request, exc: Exception):
    logger.exception(
        "Unhandled exception on %s (correlation_id=%s)",
        request.path,
        get_current_correlation_id(),
    )
    message = str(exc) if settings.DEBUG else "Internal server error."
    return api.create_response(
        request,
        _error(500, "InternalError", message),
        status=500,
    )