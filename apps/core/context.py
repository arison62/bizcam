"""
apps/core/context.py — Execution context shared across layers.

ContextVars carry transversal data (security, audit, logs):
- organization_id: tenant isolation boundary.
- user_id: audit trail.
- correlation_id: end-to-end trace.

RULE: ContextVar = transversal data only. Never for business dependencies
(Services, Repositories) — those are injected explicitly.
"""

from __future__ import annotations

import contextvars
import logging
import uuid
from contextlib import contextmanager
from typing import Final, Generator, Optional

from pydantic import BaseModel, ConfigDict

logger = logging.getLogger(__name__)


# -----------------------------------------------------------------------------
# Sentinel — distinguishes "leave unchanged" from "set to None"
# -----------------------------------------------------------------------------

class _Unset:
    __slots__ = ()

    def __repr__(self) -> str:
        return "<unset>"


UNSET: Final = _Unset()


# -----------------------------------------------------------------------------
# ContextVars (private — access via getters/setters)
# -----------------------------------------------------------------------------

_organization_id: contextvars.ContextVar[Optional[uuid.UUID]] = contextvars.ContextVar(
    "organization_id", default=None
)
_user_id: contextvars.ContextVar[Optional[uuid.UUID]] = contextvars.ContextVar(
    "user_id", default=None
)
_correlation_id: contextvars.ContextVar[Optional[uuid.UUID]] = contextvars.ContextVar(
    "correlation_id", default=None
)


# -----------------------------------------------------------------------------
# Snapshot (Pydantic, immutable)
# -----------------------------------------------------------------------------

class RequestContext(BaseModel):
    """Immutable snapshot of the execution context.

    Useful for:
    - Passing context explicitly to a Huey task (avoids implicit magic).
    - Unit tests that inject context without middlewares.
    - Structured logging.
    """
    model_config = ConfigDict(frozen=True)

    organization_id: Optional[uuid.UUID] = None
    user_id: Optional[uuid.UUID] = None
    correlation_id: Optional[uuid.UUID] = None

    def is_empty(self) -> bool:
        return all(v is None for v in (
            self.organization_id, self.user_id, self.correlation_id,
        ))


# -----------------------------------------------------------------------------
# Public getters / setters
# -----------------------------------------------------------------------------

def set_current_organization_id(
    organization_id: Optional[uuid.UUID],
) -> contextvars.Token:
    return _organization_id.set(organization_id)


def get_current_organization_id() -> Optional[uuid.UUID]:
    return _organization_id.get()


def set_current_user_id(user_id: Optional[uuid.UUID]) -> contextvars.Token:
    return _user_id.set(user_id)


def get_current_user_id() -> Optional[uuid.UUID]:
    return _user_id.get()


def set_current_correlation_id(correlation_id: Optional[uuid.UUID]) -> contextvars.Token:
    return _correlation_id.set(correlation_id)


def get_current_correlation_id() -> uuid.UUID:
    """Return the current correlation_id.

    In production it's always set by `CorrelationIdMiddleware`. The fallback
    exists for tests, CLI scripts, and ad-hoc Huey tasks — logged at DEBUG to
    avoid noise from those expected contexts.
    """
    current = _correlation_id.get()
    if current is None:
        current = uuid.uuid4()
        _correlation_id.set(current)
        logger.debug("No correlation_id in context — fallback generated: %s", current)
    return current


# -----------------------------------------------------------------------------
# Main context manager
# -----------------------------------------------------------------------------

@contextmanager
def request_context(
    organization_id: Optional[uuid.UUID] | _Unset = UNSET,
    user_id: Optional[uuid.UUID] | _Unset = UNSET,
    correlation_id: Optional[uuid.UUID] | _Unset = UNSET,
) -> Generator[RequestContext, None, None]:
    """Safe context manager for an HTTP request or a Huey task.

    Only variables EXPLICITLY passed are modified; `UNSET` leaves a variable
    untouched. This allows nested middlewares to compose without clobbering
    each other.
    """
    tokens: list[tuple[contextvars.ContextVar, contextvars.Token]] = []

    if organization_id is not UNSET:
        tokens.append((_organization_id, _organization_id.set(organization_id)))

    if user_id is not UNSET:
        tokens.append((_user_id, _user_id.set(user_id)))

    if correlation_id is not UNSET:
        effective = correlation_id or uuid.uuid4()
        tokens.append((_correlation_id, _correlation_id.set(effective)))

    snapshot = RequestContext(
        organization_id=_organization_id.get(),
        user_id=_user_id.get(),
        correlation_id=_correlation_id.get(),
    )

    try:
        yield snapshot
    finally:
        for var, token in reversed(tokens):
            var.reset(token)


# -----------------------------------------------------------------------------
# Capture / restore (Huey, Celery, threads)
# -----------------------------------------------------------------------------

def capture_request_context() -> RequestContext:
    """Capture the current context for explicit transmission to an async task.

    Avoids implicit `copy_context()` which can carry parasitic state across
    requests.
    """
    return RequestContext(
        organization_id=get_current_organization_id(),
        user_id=get_current_user_id(),
        correlation_id=get_current_correlation_id(),
    )


@contextmanager
def restore_request_context(ctx: RequestContext) -> Generator[None, None, None]:
    """Restore a captured context inside a Huey/Celery task.

    Usage:
        @huey.task()
        def my_task(ctx_snapshot: RequestContext):
            with restore_request_context(ctx_snapshot):
                service.execute()
    """
    with request_context(
        organization_id=ctx.organization_id,
        user_id=ctx.user_id,
        correlation_id=ctx.correlation_id,
    ):
        yield