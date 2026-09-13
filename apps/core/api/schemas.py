"""
apps/core/api/schemas.py — Harmonized API response envelopes.

These are transport-level envelopes, distinct from `BaseDTO` (which handles
domain-model conversion). They never inherit from `BaseDTO`: the `from_model`
helpers would not make sense here.

Every endpoint returns a `StandardResponse[T]`, a `PaginatedResponse[T]`,
or an `ErrorResponse` (produced exclusively by exception handlers).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Generic, List, Optional, TypeVar

from pydantic import BaseModel, ConfigDict, Field


T = TypeVar("T")


class MetaSchema(BaseModel):
    """Response metadata for tracing and debugging."""
    model_config = ConfigDict(frozen=True)

    timestamp: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Exact time the response was produced.",
    )
    request_id: Optional[str] = Field(
        None,
        description="Correlation id for log tracing (from CorrelationIdMiddleware).",
    )


class PaginationSchema(BaseModel):
    model_config = ConfigDict(frozen=True)

    current_page: int
    page_size: int
    total_items: int
    total_pages: int
    has_next_page: bool


class ErrorDetail(BaseModel):
    """Field-level error detail (typically from validation)."""
    model_config = ConfigDict(frozen=True)

    field: Optional[str] = Field(None, description="Field that failed validation.")
    issue: str = Field(..., description="Human-readable error message.")


class ErrorPayload(BaseModel):
    model_config = ConfigDict(frozen=True)

    type: str = Field(..., description="Error type (e.g., ValidationError, NotFound).")
    details: Optional[List[ErrorDetail]] = Field(
        None, description="Validation details, when applicable."
    )


class StandardResponse(BaseModel, Generic[T]):
    """Envelope for a single-resource successful response."""
    model_config = ConfigDict(frozen=True)

    success: bool = True
    status_code: int = 200
    message: str
    data: Optional[T] = None
    metadata: MetaSchema


class PaginatedResponse(BaseModel, Generic[T]):
    """Envelope for a paginated collection response.

    `data` holds the items (not `items`), per project convention.
    """
    model_config = ConfigDict(frozen=True)

    success: bool = True
    status_code: int = 200
    message: str
    data: List[T] = Field(default_factory=list)
    pagination: PaginationSchema
    metadata: MetaSchema


class ErrorResponse(BaseModel):
    """Envelope for ALL error responses."""
    model_config = ConfigDict(frozen=True)

    success: bool = False
    status_code: int
    message: str
    error: ErrorPayload
    metadata: MetaSchema