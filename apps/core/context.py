"""
apps/core/context.py — Contexte d'exécution partagé.

Ces `ContextVar` portent, pour la durée d'une requête HTTP (ou d'une tâche
Huey), les informations transverses dont plusieurs couches ont besoin sans
se les passer explicitement en paramètre partout :

- organization_id : frontière RLS (section 5.3 / 12 du schéma SQL).
  Positionné par `OrganizationContextMiddleware` et répliqué en session
  PostgreSQL via `SET LOCAL app.organization_id`.
- branch_ids : filtrage applicatif (PAS une frontière RLS).
- user_id : audit et traçabilité.
- correlation_id : trace un flux de bout en bout.

Pourquoi des ContextVar et pas `request.organization_id` directement ?
Parce que l'Event Bus, les Repositories et les tâches Huey ne reçoivent
jamais `request` (règle d'or, section 1) mais doivent résoudre le tenant
courant. Les ContextVar traversent les frontières de couches sans polluer
les signatures métier.

*RÈGLE D'OR* : ContextVar = données transverses (sécurité, audit, log).
Jamais pour des dépendances métier (Services, Repositories, Policies) —
celles-là s'injectent explicitement.
"""

import contextvars
import logging
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Final, Generator, Optional

logger = logging.getLogger(__name__)

# -------------------------------------------------------------------------------
# Sentinel pour distinguer "ne pas toucher" de "mettre à None"
# -------------------------------------------------------------------------------

class _Unset:
    __slots__ = ()
    def __repr__(self) -> str:
        return "<unset>"

UNSET: Final = _Unset()


# -------------------------------------------------------------------------------
# Déclaration des ContextVar (privées — passer par les getters/setters publics)
# -------------------------------------------------------------------------------

_organization_id: contextvars.ContextVar[Optional[uuid.UUID]] = contextvars.ContextVar(
    "organization_id", default=None
)
_branch_ids: contextvars.ContextVar[Optional[frozenset[uuid.UUID]]] = contextvars.ContextVar(
    "branch_ids", default=None
)
_user_id: contextvars.ContextVar[Optional[uuid.UUID]] = contextvars.ContextVar(
    "user_id", default=None
)
_correlation_id: contextvars.ContextVar[Optional[uuid.UUID]] = contextvars.ContextVar(
    "correlation_id", default=None
)


# ---------------------------------------------------------------------------
# Dataclass immuable pour transporter le contexte explicitement quand besoin
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class RequestContext:
    """Snapshot du contexte d'exécution. Utile pour :
    - Le passer explicitement à une tâche Huey (éviter la magie implicite).
    - Les tests unitaires qui veulent injecter un contexte sans middleware.
    - Le logging structuré (sérialisation sûre).
    """
    organization_id: Optional[uuid.UUID] = None
    branch_ids: Optional[frozenset[uuid.UUID]] = None
    user_id: Optional[uuid.UUID] = None
    correlation_id: Optional[uuid.UUID] = None

    def is_empty(self) -> bool:
        return all(v is None for v in (
            self.organization_id, self.branch_ids, self.user_id, self.correlation_id
        ))


# -------------------------------------------------------------------------------
# Getters / Setters publics
# -------------------------------------------------------------------------------

# ─── Organization (frontière RLS) ───

def set_current_organization_id(organization_id: Optional[uuid.UUID]) -> contextvars.Token:
    """Positionne l'organisation courante. Retourne le token pour reset()."""
    return _organization_id.set(organization_id)


def get_current_organization_id() -> Optional[uuid.UUID]:
    return _organization_id.get()


# ─── Branch scope (filtrage applicatif) ───

def set_current_branch_ids(branch_ids: Optional[frozenset[uuid.UUID]]) -> contextvars.Token:
    return _branch_ids.set(branch_ids)


def get_current_branch_ids() -> Optional[frozenset[uuid.UUID]]:
    return _branch_ids.get()


# ─── Utilisateur courant ───

def set_current_user_id(user_id: Optional[uuid.UUID]) -> contextvars.Token:
    return _user_id.set(user_id)


def get_current_user_id() -> Optional[uuid.UUID]:
    return _user_id.get()


# ─── Correlation id ───

def set_current_correlation_id(correlation_id: Optional[uuid.UUID]) -> contextvars.Token:
    return _correlation_id.set(correlation_id)


def get_current_correlation_id() -> uuid.UUID:
    """Retourne le correlation_id du contexte actuel.

    En environnement de production, il est toujours initialisé par le
    middleware. En test ou script one-off, on génère un fallback mais on
    log un warning pour détecter les fuites d'initialisation.
    """
    current = _correlation_id.get()
    if current is None:
        current = uuid.uuid4()
        _correlation_id.set(current)
        logger.warning(
            "CorrelationId manquant dans le contexte — génération fallback %s. "
            "Le middleware n'a pas été exécuté (test sans client HTTP, script CLI, "
            "tâche Huey sans contexte ?)",
            current,
        )
    return current


# -------------------------------------------------------------------------------
# Context manager principal
# -------------------------------------------------------------------------------

@contextmanager
def request_context(
    organization_id: Optional[uuid.UUID] | _Unset = UNSET,
    branch_ids: Optional[frozenset[uuid.UUID]] | Optional[list[uuid.UUID]] | _Unset = UNSET,
    user_id: Optional[uuid.UUID] | _Unset = UNSET,
    correlation_id: Optional[uuid.UUID] | _Unset = UNSET,
) -> Generator[RequestContext, None, None]:
    """Context manager sûr pour encapsuler une requête HTTP ou une tâche Huey.

    Garantit que chaque ContextVar est correctement restaurée à sa valeur
    précédente via `reset(token)`, même en cas d'exception ou de set()
    imbriqués. Compatible avec les workers WSGI/ASGI réutilisés et PgBouncer
    en mode transaction pooling.

    Seules les variables EXPLICITEMENT passées sont modifiées. Passer UNSET
    (la valeur par défaut) laisse la variable inchangée — indispensable
    pour que plusieurs middlewares imbriqués ne s'écrasent pas.
    """
    tokens: list[tuple[contextvars.ContextVar, contextvars.Token]] = []

    # ─── Organization ───
    if organization_id is not UNSET:
        tokens.append((_organization_id, _organization_id.set(organization_id)))

    # ─── Branches ───
    if branch_ids is not UNSET:
        normalized_branches: Optional[frozenset[uuid.UUID]] = None
        if branch_ids is not None:
            normalized_branches = frozenset(branch_ids)
        tokens.append((_branch_ids, _branch_ids.set(normalized_branches)))

    # ─── User ───
    if user_id is not UNSET:
        tokens.append((_user_id, _user_id.set(user_id)))

    # ─── Correlation ───
    if correlation_id is not UNSET:
        effective_correlation = correlation_id or uuid.uuid4()
        tokens.append((_correlation_id, _correlation_id.set(effective_correlation)))

    # Snapshot de l'état ACTUEL après les modifications
    snapshot = RequestContext(
        organization_id=_organization_id.get(),
        branch_ids=_branch_ids.get(),
        user_id=_user_id.get(),
        correlation_id=_correlation_id.get(),
    )

    try:
        logger.debug("Contexte initialisé : %s", snapshot)
        yield snapshot
    finally:
        for var, token in reversed(tokens):
            var.reset(token)
        logger.debug("Contexte restauré")


# -------------------------------------------------------------------------------
# Capture / restauration explicite (pour Huey, Celery, threads)
# -------------------------------------------------------------------------------

def capture_request_context() -> RequestContext:
    """Capture un snapshot du contexte actuel pour le transmettre explicitement
    à une tâche asynchrone (Huey, Celery, thread pool).

    Évite la magie noire du `copy_context()` implicite qui peut traîner des
    états parasites sur plusieurs requêtes.
    """
    return RequestContext(
        organization_id=get_current_organization_id(),
        branch_ids=get_current_branch_ids(),
        user_id=get_current_user_id(),
        correlation_id=get_current_correlation_id(),  # génère si besoin
    )


@contextmanager
def restore_request_context(ctx: RequestContext) -> Generator[None, None, None]:
    """Restaure un contexte capturé dans une tâche Huey/Celery.

    Usage :
        @huey.task()
        def ma_tache(ctx_snapshot: RequestContext):
            with restore_request_context(ctx_snapshot):
                service.executer()
    """
    with request_context(
        organization_id=ctx.organization_id,
        branch_ids=ctx.branch_ids,
        user_id=ctx.user_id,
        correlation_id=ctx.correlation_id,
    ):
        yield
