# apps/core/context.py
"""
Contexte d'exécution partagé (ContextVars).
Transporte les données transverses (sécurité, audit, logs) : organization_id, user_id, correlation_id.

RÈGLE : Réservé aux données transverses. Ne jamais utiliser pour injecter des dépendances métier.
"""

from __future__ import annotations

import contextvars
import logging
import uuid
from contextlib import contextmanager
from typing import Final, Generator, Optional

from pydantic import BaseModel, ConfigDict

logger = logging.getLogger(__name__)


class _Unset:
    """Sentinelle permettant de distinguer 'ne pas modifier' de 'définir à None'."""
    __slots__ = ()

    def __repr__(self) -> str:
        return "<unset>"


UNSET: Final = _Unset()


# Variables de contexte (privées — accès via getters/setters)
_organization_id: contextvars.ContextVar[Optional[uuid.UUID]] = contextvars.ContextVar(
    "organization_id", default=None
)
_user_id: contextvars.ContextVar[Optional[uuid.UUID]] = contextvars.ContextVar(
    "user_id", default=None
)
_correlation_id: contextvars.ContextVar[Optional[uuid.UUID]] = contextvars.ContextVar(
    "correlation_id", default=None
)


class RequestContext(BaseModel):
    """
    Capture immuable du contexte d'exécution.
    Utile pour transmettre explicitement le contexte à une tâche asynchrone (Huey)
    ou pour des tests unitaires sans middleware.
    """
    model_config = ConfigDict(frozen=True)

    organization_id: Optional[uuid.UUID] = None
    user_id: Optional[uuid.UUID] = None
    correlation_id: Optional[uuid.UUID] = None

    def is_empty(self) -> bool:
        return all(v is None for v in (
            self.organization_id, self.user_id, self.correlation_id,
        ))


def set_current_organization_id(organization_id: Optional[uuid.UUID]) -> contextvars.Token:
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
    """
    Retourne le correlation_id courant.
    Génère un fallback silencieux si appelé hors d'un cycle de requête (ex: scripts CLI).
    """
    current = _correlation_id.get()
    if current is None:
        current = uuid.uuid4()
        _correlation_id.set(current)
        logger.debug("Aucun correlation_id dans le contexte — génération d'un fallback : %s", current)
    return current


@contextmanager
def request_context(
    organization_id: Optional[uuid.UUID] | _Unset = UNSET,
    user_id: Optional[uuid.UUID] | _Unset = UNSET,
    correlation_id: Optional[uuid.UUID] | _Unset = UNSET,
) -> Generator[RequestContext, None, None]:
    """
    Gestionnaire de contexte sécurisé pour une requête HTTP ou une tâche Huey.
    Seules les variables explicitement fournies sont modifiées.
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


def capture_request_context() -> RequestContext:
    """Capture le contexte courant pour transmission explicite (ex: tâches asynchrones)."""
    return RequestContext(
        organization_id=get_current_organization_id(),
        user_id=get_current_user_id(),
        correlation_id=get_current_correlation_id(),
    )


@contextmanager
def restore_request_context(ctx: RequestContext) -> Generator[None, None, None]:
    """
    Restaure un contexte capturé. Idéal pour l'intérieur d'une tâche Huey/Celery.
    """
    with request_context(
        organization_id=ctx.organization_id,
        user_id=ctx.user_id,
        correlation_id=ctx.correlation_id,
    ):
        yield