# apps/iam/services/authorization.py
"""
Service d'autorisation hiérarchique (RBAC multi-tenants).
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from typing import Optional

from django.db.models import Q

from apps.core.audit.services import audit_service
from apps.core.context import get_current_organization_id
from apps.iam.services.hierarchy import lineage_of

logger = logging.getLogger(__name__)


class AuthorizationService:
    """Service sans état évaluant les règles d'autorisation en remontant le graphe."""

    def authorize(
        self,
        user,
        permission_code: str,
        target,
        *,
        lineage: list[uuid.UUID] | None = None,
        allow_inactive_target: bool = False,
    ) -> bool:
        """
        Vérifie si l'utilisateur possède la permission sur l'organisation cible.
        Retourne un booléen (ne lève jamais d'exception).
        """
        from apps.iam.models.membership import Membership
        from apps.iam.models.permission import Permission
        from apps.iam.models.role import RolePermission
        from apps.iam.models.role_assignment import RoleAssignment

        # 0. Vérification fail-closed de la chaîne active (sauf réactivation explicite)
        if not allow_inactive_target and not getattr(target, "is_active", False):
            return False

        # 1. La permission doit exister et être active dans le registre
        perm = (
            Permission.objects.filter(code=permission_code, is_active=True)
            .only("id", "platform_only")
            .first()
        )
        if perm is None:
            return False

        # 2. Superutilisateurs vs permissions réservées à la plateforme
        if getattr(user, "is_superuser", False):
            return True
        if perm.platform_only:
            return False

        # 3. L'utilisateur doit être membre actif du tenant racine (root_id)
        membership = (
            Membership.objects.filter(
                user_id=user.id,
                organization_id=target.root_id,
                status=Membership.Status.ACTIVE,
            )
            .only("id")
            .first()
        )
        if membership is None:
            return False

        # 4. Construction du filtre de périmètre (direct sur target OU propagé depuis un ancêtre actif)
        if getattr(target, "parent_id", None) is None:
            scope_filter = Q(organization_id=target.id)
            if not allow_inactive_target:
                scope_filter &= Q(organization__is_active=True)
        else:
            if lineage is None:
                lineage = lineage_of(target.id)
            ancestor_ids = [oid for oid in lineage if oid != target.id]
            direct_q = Q(organization_id=target.id)
            if not allow_inactive_target:
                direct_q &= Q(organization__is_active=True)
            ancestor_q = Q(
                propagate=True,
                organization_id__in=ancestor_ids,
                organization__is_active=True,
            )
            scope_filter = direct_q | ancestor_q

        covering_role_ids = (
            RoleAssignment.objects.active()
            .filter(
                membership=membership,
                role__is_active=True,
            )
            .filter(Q(role__organization__isnull=True) | Q(role__organization_id=target.root_id))
            .filter(scope_filter)
            .values_list("role_id", flat=True)
        )

        # 5. Validation finale : au moins un des rôles possède la permission demandée
        return RolePermission.objects.filter(
            role_id__in=covering_role_ids,
            permission_id=perm.id,
        ).exists()

    def check_permission(
        self,
        *,
        user,
        permission_code: str,
        organization_id: Optional[uuid.UUID] = None,
    ) -> tuple[Optional[uuid.UUID], bool]:
        """
        Point d'entrée pour `POST /authorization/check` (P2).
        Ne lève jamais d'erreur et n'écrit aucun audit.
        Retourne `(resolved_organization_id, allowed)`.
        """
        from apps.iam.models.organization import Organization

        effective_org_id = organization_id or get_current_organization_id()
        if effective_org_id is None:
            return None, False

        target = (
            Organization.objects.filter(id=effective_org_id, is_active=True)
            .only("id", "parent_id", "root_id", "is_active")
            .first()
        )
        if target is None:
            return effective_org_id, False

        return target.id, self.authorize(user, permission_code, target)

    def authorize_or_raise(
        self,
        user,
        permission_code: str,
        target,
        *,
        lineage: list[uuid.UUID] | None = None,
        allow_inactive_target: bool = False,
        message: str | None = None,
        audit: bool = True,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> None:
        from apps.core.exceptions import PermissionDeniedError

        if self.authorize(
            user,
            permission_code,
            target,
            lineage=lineage,
            allow_inactive_target=allow_inactive_target,
        ):
            return

        if audit:
            self._record_denial(
                user=user,
                permission_code=permission_code,
                target=target,
                ip_address=ip_address,
                user_agent=user_agent,
            )

        raise PermissionDeniedError(
            message or f"Permission '{permission_code}' manquante sur l'organisation {target.id}."
        )

    @staticmethod
    def _record_denial(*, user, permission_code, target, ip_address, user_agent) -> None:
        try:
            audit_service.log_security_event(
                event_type="PERMISSION_DENIED",
                organization_id=getattr(target, "root_id", None) or target.id,
                user_id=getattr(user, "id", None),
                ip_address=ip_address,
                user_agent=user_agent,
                metadata={"permission_code": permission_code, "organization_id": str(target.id)},
            )
        except Exception:
            logger.exception("Échec de l'enregistrement de l'audit PERMISSION_DENIED.")


@dataclass
class ScopedAuthorizer:
    """Utilitaire regroupant plusieurs vérifications d'autorisations sur une même cible."""

    user: object
    target: object
    allow_inactive_target: bool = False
    _service: AuthorizationService = field(
        default_factory=AuthorizationService, init=False, repr=False
    )
    _lineage: list[uuid.UUID] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        if getattr(self.target, "parent_id", None) is None:
            self._lineage = [self.target.id]
        else:
            self._lineage = lineage_of(self.target.id)

    def can(self, permission_code: str) -> bool:
        return self._service.authorize(
            self.user,
            permission_code,
            self.target,
            lineage=self._lineage,
            allow_inactive_target=self.allow_inactive_target,
        )

    def require(
        self,
        permission_code: str,
        *,
        message: str | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> None:
        self._service.authorize_or_raise(
            self.user,
            permission_code,
            self.target,
            lineage=self._lineage,
            allow_inactive_target=self.allow_inactive_target,
            message=message,
            ip_address=ip_address,
            user_agent=user_agent,
        )


authorization_service = AuthorizationService()