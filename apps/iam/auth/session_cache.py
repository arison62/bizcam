# apps/iam/auth/session_cache.py
"""
Cache du périmètre organisationnel de l'utilisateur (`OrganizationContextCache`) :
- Organisation active sélectionnée (`iam:v1:user_active_org:{user_id}`)
- Ensemble des organisations accessibles via `RoleAssignment` (`iam:v1:user_orgs:{user_id}`)

Important :
- Ce module NE met PAS en cache l'état d'authentification des sessions.
  La validité des sessions, de l'utilisateur et de l'appareil est portée exclusivement par
  `django.contrib.sessions` (`SessionStore`) et `DjangoSessionMeta` dans `session_lifecycle.py`.
- L'instance exportée conserve l'alias `session_cache` (en plus de `org_context_cache`)
  pour la compatibilité des imports dans `organization.py`, `role.py`, `user.py` et `middleware.py`.
"""

from __future__ import annotations

import logging
import uuid
from typing import Iterable, Optional

from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger("app.iam.org_cache")

DEFAULT_ACCESSIBLE_ORGS_TTL_SECONDS = 300
ACTIVE_ORG_TTL_SECONDS = 7 * 24 * 3600


class OrganizationContextCache:
    """Gestionnaire de cache pour l'organisation active et les organisations accessibles d'un utilisateur."""

    @staticmethod
    def _cfg() -> tuple[int, str]:
        cfg = getattr(settings, "IAM_ORG_CACHE", None) or getattr(settings, "SESSION_CACHE", {})
        pos_ttl = int(cfg.get("POSITIVE_TTL", DEFAULT_ACCESSIBLE_ORGS_TTL_SECONDS))
        version = str(cfg.get("VERSION", "v1"))
        return pos_ttl, version

    def _user_active_org_key(self, user_id: uuid.UUID) -> str:
        _, version = self._cfg()
        return f"iam:{version}:user_active_org:{user_id}"

    def _user_accessible_orgs_key(self, user_id: uuid.UUID) -> str:
        _, version = self._cfg()
        return f"iam:{version}:user_orgs:{user_id}"

    def get_user_active_organization_id(self, user_id: uuid.UUID) -> Optional[uuid.UUID]:
        raw = cache.get(self._user_active_org_key(user_id))
        if not raw:
            return None
        try:
            return uuid.UUID(str(raw))
        except ValueError:
            cache.delete(self._user_active_org_key(user_id))
            return None

    def set_user_active_organization_id(
        self,
        *,
        user_id: uuid.UUID,
        organization_id: Optional[uuid.UUID],
    ) -> None:
        key = self._user_active_org_key(user_id)
        if organization_id is None:
            cache.delete(key)
        else:
            cache.set(key, str(organization_id), timeout=ACTIVE_ORG_TTL_SECONDS)

    def get_cached_accessible_org_ids(self, user_id: uuid.UUID) -> Optional[set[uuid.UUID]]:
        """Retourne l'ensemble des `organization_id` où l'utilisateur possède un `RoleAssignment` actif."""
        raw = cache.get(self._user_accessible_orgs_key(user_id))
        if raw is None:
            return None
        try:
            return {uuid.UUID(str(val)) for val in raw}
        except (ValueError, TypeError):
            cache.delete(self._user_accessible_orgs_key(user_id))
            return None

    def set_cached_accessible_org_ids(
        self,
        user_id: uuid.UUID,
        org_ids: set[uuid.UUID] | list[uuid.UUID],
    ) -> None:
        """Met en cache la liste des UUIDs d'organisations accessibles par l'utilisateur."""
        pos_ttl, _ = self._cfg()
        cache.set(
            self._user_accessible_orgs_key(user_id),
            [str(oid) for oid in org_ids],
            timeout=pos_ttl,
        )

    def clear_user_accessible_orgs(self, user_id: uuid.UUID) -> None:
        """Invalide le cache des organisations accessibles d'un utilisateur."""
        cache.delete(self._user_accessible_orgs_key(user_id))

    def clear_users_accessible_orgs(self, user_ids: Iterable[uuid.UUID]) -> None:
        """Invalide en lot le cache des organisations accessibles de plusieurs utilisateurs."""
        keys = [self._user_accessible_orgs_key(uid) for uid in set(user_ids)]
        if keys:
            cache.delete_many(keys)


org_context_cache = OrganizationContextCache()
session_cache = org_context_cache