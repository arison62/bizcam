# apps/core/context.py
"""
Contexte d'exécution partagé (ContextVars).
Transporte les données transverses (sécurité, audit, logs, session et multi-organisation) :
- `organization_id` : organisation courante sélectionnée par l'utilisateur
- `user_id` : identifiant de l'utilisateur authentifié
- `session_id` : identifiant de la session IAM active (`apps.iam.models.DjangoSessionMeta`)
- `correlation_id` : identifiant de traçabilité de bout en bout
- `ip_address` / `user_agent` : métadonnées réseau de la requête courante

RÈGLE : Réservé aux données transverses. Ne jamais utiliser pour injecter des dépendances métier.
"""

from __future__ import annotations

import contextvars
import logging
import uuid
from contextlib import contextmanager
from typing import Final, Generator, Optional

from pydantic import BaseModel, ConfigDict

from apps.core.exceptions import PermissionDeniedError

logger = logging.getLogger(__name__)


class _Unset:
    """Sentinelle permettant de distinguer 'ne pas modifier' de 'définir à None'."""

    __slots__ = ()

    def __repr__(self) -> str:
        return "<unset>"


UNSET: Final = _Unset()


# Variables de contexte (privées — accès exclusivement via getters/setters)
_organization_id: contextvars.ContextVar[Optional[uuid.UUID]] = contextvars.ContextVar(
    "organization_id", default=None
)
_user_id: contextvars.ContextVar[Optional[uuid.UUID]] = contextvars.ContextVar(
    "user_id", default=None
)
_session_id: contextvars.ContextVar[Optional[uuid.UUID]] = contextvars.ContextVar(
    "session_id", default=None
)
_correlation_id: contextvars.ContextVar[Optional[uuid.UUID]] = contextvars.ContextVar(
    "correlation_id", default=None
)
_ip_address: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar(
    "ip_address", default=None
)
_user_agent: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar(
    "user_agent", default=None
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
    session_id: Optional[uuid.UUID] = None
    correlation_id: Optional[uuid.UUID] = None
    ip_address: Optional[str] = None
    user_agent: Optional[str] = None

    def is_empty(self) -> bool:
        return all(
            v is None
            for v in (
                self.organization_id,
                self.user_id,
                self.session_id,
                self.correlation_id,
            )
        )


# ==============================================================================
# Getters & Setters
# ==============================================================================

def set_current_organization_id(organization_id: Optional[uuid.UUID]) -> contextvars.Token:
    return _organization_id.set(organization_id)


def get_current_organization_id() -> Optional[uuid.UUID]:
    return _organization_id.get()


def require_current_organization_id() -> uuid.UUID:
    """Retourne l'`organization_id` courant ou lève une `PermissionDeniedError`."""
    org_id = _organization_id.get()
    if org_id is None:
        raise PermissionDeniedError(
            "Aucune organisation active sélectionnée dans le contexte."
        )
    return org_id


def set_current_user_id(user_id: Optional[uuid.UUID]) -> contextvars.Token:
    return _user_id.set(user_id)


def get_current_user_id() -> Optional[uuid.UUID]:
    return _user_id.get()


def require_current_user_id() -> uuid.UUID:
    """Retourne le `user_id` courant ou lève une `PermissionDeniedError`."""
    uid = _user_id.get()
    if uid is None:
        raise PermissionDeniedError("Utilisateur non authentifié dans le contexte.")
    return uid


def set_current_session_id(session_id: Optional[uuid.UUID]) -> contextvars.Token:
    return _session_id.set(session_id)


def get_current_session_id() -> Optional[uuid.UUID]:
    return _session_id.get()


def set_current_correlation_id(correlation_id: Optional[uuid.UUID]) -> contextvars.Token:
    return _correlation_id.set(correlation_id)


def get_current_correlation_id() -> uuid.UUID:
    """
    Retourne le `correlation_id` courant.
    Génère un fallback silencieux si appelé hors d'un cycle de requête (ex: scripts CLI).
    """
    current = _correlation_id.get()
    if current is None:
        current = uuid.uuid4()
        _correlation_id.set(current)
        logger.debug(
            "Aucun correlation_id dans le contexte — génération d'un fallback : %s", current
        )
    return current


def set_current_ip_address(ip_address: Optional[str]) -> contextvars.Token:
    return _ip_address.set(ip_address)


def get_current_ip_address() -> Optional[str]:
    return _ip_address.get()


def set_current_user_agent(user_agent: Optional[str]) -> contextvars.Token:
    return _user_agent.set(user_agent)


def get_current_user_agent() -> Optional[str]:
    return _user_agent.get()


# ==============================================================================
# Gestionnaires de contexte (HTTP / Huey / Tests)
# ==============================================================================

@contextmanager
def request_context(
    organization_id: Optional[uuid.UUID] | _Unset = UNSET,
    user_id: Optional[uuid.UUID] | _Unset = UNSET,
    session_id: Optional[uuid.UUID] | _Unset = UNSET,
    correlation_id: Optional[uuid.UUID] | _Unset = UNSET,
    ip_address: Optional[str] | _Unset = UNSET,
    user_agent: Optional[str] | _Unset = UNSET,
) -> Generator[RequestContext, None, None]:
    """
    Gestionnaire de contexte sécurisé pour une requête HTTP ou une tâche Huey.
    Seules les variables explicitement fournies sont modifiées et restaurées en sortie.
    """
    tokens: list[tuple[contextvars.ContextVar, contextvars.Token]] = []

    if organization_id is not UNSET:
        tokens.append((_organization_id, _organization_id.set(organization_id)))

    if user_id is not UNSET:
        tokens.append((_user_id, _user_id.set(user_id)))

    if session_id is not UNSET:
        tokens.append((_session_id, _session_id.set(session_id)))

    if correlation_id is not UNSET:
        effective = correlation_id or uuid.uuid4()
        tokens.append((_correlation_id, _correlation_id.set(effective)))

    if ip_address is not UNSET:
        tokens.append((_ip_address, _ip_address.set(ip_address)))

    if user_agent is not UNSET:
        tokens.append((_user_agent, _user_agent.set(user_agent)))

    snapshot = RequestContext(
        organization_id=_organization_id.get(),
        user_id=_user_id.get(),
        session_id=_session_id.get(),
        correlation_id=_correlation_id.get(),
        ip_address=_ip_address.get(),
        user_agent=_user_agent.get(),
    )

    try:
        yield snapshot
    finally:
        for var, token in reversed(tokens):
            var.reset(token)


def capture_request_context() -> RequestContext:
    """Capture le contexte courant pour transmission explicite (ex: tâches asynchrones Huey)."""
    return RequestContext(
        organization_id=get_current_organization_id(),
        user_id=get_current_user_id(),
        session_id=get_current_session_id(),
        correlation_id=get_current_correlation_id(),
        ip_address=get_current_ip_address(),
        user_agent=get_current_user_agent(),
    )


@contextmanager
def restore_request_context(ctx: RequestContext) -> Generator[None, None, None]:
    """Restaure un contexte capturé à l'intérieur d'une tâche asynchrone Huey."""
    with request_context(
        organization_id=ctx.organization_id,
        user_id=ctx.user_id,
        session_id=ctx.session_id,
        correlation_id=ctx.correlation_id,
        ip_address=ctx.ip_address,
        user_agent=ctx.user_agent,
    ):
        yield
