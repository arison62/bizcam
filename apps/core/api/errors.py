# apps/core/api/errors.py
"""
Construction unique de l'enveloppe d'erreur `ErrorResponse`.

- `build_error_payload` : pour les handlers Django Ninja (`api.create_response`).
- `build_error_response` : pour du code hors Ninja (middlewares) -> `JsonResponse`.
"""

from __future__ import annotations

from typing import Optional, Sequence

from django.http import HttpRequest, JsonResponse

from apps.core.api.meta import build_meta
from apps.core.api.schemas import ErrorDetail, ErrorPayload, ErrorResponse


def build_error_payload(
    status: int,
    error_type: str,
    message: str,
    details: Optional[Sequence[ErrorDetail]] = None,
) -> ErrorResponse:
    """Construit l'enveloppe d'erreur standardisée."""
    return ErrorResponse(
        status_code=status,
        message=message,
        error=ErrorPayload(type=error_type, details=list(details) if details else None),
        metadata=build_meta(),
    )


def build_error_response(
    request: Optional[HttpRequest],
    status: int,
    error_type: str,
    message: str,
    details: Optional[Sequence[ErrorDetail]] = None,
) -> JsonResponse:
    """
    Retourne une `JsonResponse` au format `ErrorResponse`.
    `request` est conservé dans la signature (extensions futures : langue, etc.).
    """
    payload = build_error_payload(status, error_type, message, details)
    return JsonResponse(payload.model_dump(mode="json"), status=status)
