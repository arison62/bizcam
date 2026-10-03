"""
Service d'autorisation hiérarchique (RBAC multi-tenants).

Permet de vérifier si un utilisateur possède une permission spécifique 
sur une organisation cible exacte (racine, agence, ou sous-entité).
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field

from django.db.models import Q

from apps.core.audit.services import audit_service
from apps.iam.services.hierarchy import lineage_of

logger = logging.getLogger("app.iam.authorization")


class AuthorizationService:
    """Service sans état évaluant les règles d'autorisation."""

    def authorize(
        self,
        user,
        permission_code: str,
        target,
        *,
        lineage: list[uuid.UUID] | None = None,
    ) -> bool:
        """
        Vérifie si l'utilisateur possède la permission sur l'organisation cible.
        Retourne un booléen (ne lève jamais d'exception).
        
        Exemple d'utilisation (pour un test silencieux ou conditionner l'UI) :
            if auth_service.authorize(request.user, "finance.reports.view", agence_douala):
                context["show_finance_tab"] = True
        
        `lineage` : Permet d'injecter la lignée de l'organisation pour optimiser 
        les appels multiples sur une même cible.
        """
        from apps.iam.models.membership import Membership
        from apps.iam.models.permission import Permission
        from apps.iam.models.role import RolePermission
        from apps.iam.models.role_assignment import RoleAssignment

        # 1. La permission doit exister et être active dans le registre.
        perm = (
            Permission.objects.filter(code=permission_code, is_active=True)
            .only("id", "platform_only")
            .first()
        )
        if perm is None:
            return False

        # 2. Les superutilisateurs ont accès à tout, sauf si la permission 
        # est réservée strictement à la plateforme technique (platform_only).
        if user.is_superuser:
            return True
        if perm.platform_only:
            return False

        # 3. L'utilisateur doit être membre actif du tenant.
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

        if lineage is None:
            lineage = lineage_of(target.id)

        # 4. Identification des rôles actifs couvrant la cible (soit directement, 
        # soit par héritage depuis un ancêtre via `propagate=True`).
        covering_role_ids = (
            RoleAssignment.objects.active()
            .filter(membership=membership, role__is_active=True)
            .filter(Q(role__organization__isnull=True) | Q(role__organization_id=target.root_id))
            .filter(Q(organization=target) | Q(propagate=True, organization_id__in=lineage))
            .values_list("role_id", flat=True)
        )

        # 5. Validation finale : au moins un des rôles possède la permission.
        return RolePermission.objects.filter(
            role_id__in=covering_role_ids, permission_id=perm.id
        ).exists()

    def authorize_or_raise(
        self,
        user,
        permission_code: str,
        target,
        *,
        lineage: list[uuid.UUID] | None = None,
        message: str | None = None,
        audit: bool = True,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> None:
        """
        Identique à `authorize()`, mais lève une `PermissionDeniedError` en cas de refus
        et enregistre l'événement de sécurité (audit) pour la traçabilité.

        Exemple d'utilisation (blocage direct d'une action métier) :
            # Dans le service de remboursement :
            auth_service.authorize_or_raise(
                user=actor, 
                permission_code="sales.orders.refund", 
                target=sale.organization
            )
            # Cette ligne ne s'exécute que si l'autorisation passe :
            sale.process_refund() 
        """
        from apps.core.exceptions import PermissionDeniedError

        if self.authorize(user, permission_code, target, lineage=lineage):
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
        """Enregistre silencieusement le refus d'accès pour l'audit."""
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
    """
    Utilitaire regroupant plusieurs vérifications d'autorisations sur une même cible.
    Calcule la lignée hiérarchique (lineage) une seule fois pour optimiser les requêtes DB.

    Exemple d'utilisation :
        auth = ScopedAuthorizer(user=actor, target=sale.organization)
        
        # 1. Lève une exception immédiate si l'une des permissions manque
        auth.require("sales.orders.refund")
        auth.require("finance.refunds.create")
        
        # 2. Test silencieux optionnel pour conditionner un comportement annexe
        if auth.can("sales.orders.notify_manager"):
            notify_manager(sale)
    """
    user: object
    target: object
    _service: AuthorizationService = field(default_factory=AuthorizationService, init=False, repr=False)
    _lineage: list[uuid.UUID] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self._lineage = lineage_of(self.target.id)

    def can(self, permission_code: str) -> bool:
        """
        Test silencieux : retourne True ou False.
        Exemple : `if auth.can("audit.logs.view"): ...`
        """
        return self._service.authorize(self.user, permission_code, self.target, lineage=self._lineage)

    def require(
        self,
        permission_code: str,
        *,
        message: str | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> None:
        """
        Action bloquante : lève une exception PermissionDeniedError si refusé.
        Exemple : `auth.require("files.delete", message="Vous ne pouvez pas supprimer ce fichier.")`
        """
        self._service.authorize_or_raise(
            self.user,
            permission_code,
            self.target,
            lineage=self._lineage,
            message=message,
            ip_address=ip_address,
            user_agent=user_agent,
        )