# apps/iam/services/permission_sync.py
"""
Gestion et synchronisation du catalogue de permissions (P1, PL1–PL4 — T6).
Assure la réconciliation entre le `PermissionRegistry` en mémoire et la base de données.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from typing import Optional

from django.db import transaction

from apps.core.audit.services import audit_service
from apps.core.context import (
    get_current_ip_address,
    get_current_organization_id,
    get_current_user_agent,
    get_current_user_id,
)
from apps.core.dtos import PaginatedResult
from apps.core.exceptions import NotFoundError
from apps.core.pagination import paginate_queryset
from apps.core.permissions.base import Permission as PermissionDef
from apps.core.permissions.base import PermissionRegistry
from apps.iam.dto.role import PermissionDTO
from apps.iam.models.organization import Organization

logger = logging.getLogger(__name__)


@dataclass
class SyncReport:
    """Rapport d'exécution de la synchronisation des permissions."""

    created: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    orphans: list[str] = field(default_factory=list)
    dry_run: bool = False

    def summary(self) -> str:
        return (
            f"created={len(self.created)} "
            f"updated={len(self.updated)} "
            f"unchanged={len(self.unchanged)} "
            f"orphans={len(self.orphans)}"
        )


class PermissionSyncService:
    """Service d'orchestration et de consultation des permissions."""

    @transaction.atomic
    def sync_all(
        self,
        *,
        dry_run: bool = False,
        actor_id: Optional[uuid.UUID] = None,
    ) -> SyncReport:
        """
        Synchronise le registre mémoire avec la base de données (PL2 — T6).
        Journalise un événement d'audit lorsque `dry_run=False`.
        """
        from apps.iam.models import Permission as PermissionModel

        registered = PermissionRegistry.get_all()
        existing: dict[str, PermissionModel] = {
            p.code: p for p in PermissionModel.objects.all()
        }
        report = SyncReport(dry_run=dry_run)

        for perm in registered:
            db_perm = existing.pop(perm.code, None)
            if db_perm is None:
                if not dry_run:
                    PermissionModel.objects.create(
                        code=perm.code,
                        resource=perm.resource,
                        action=perm.action,
                        platform_only=perm.platform_only,
                        description=perm.description,
                    )
                report.created.append(perm.code)
                continue

            if self._needs_update(db_perm, perm):
                if not dry_run:
                    db_perm.resource = perm.resource
                    db_perm.action = perm.action
                    db_perm.platform_only = perm.platform_only
                    db_perm.description = perm.description
                    db_perm.save(update_fields=[
                        "resource", "action", "platform_only", "description",
                    ])
                report.updated.append(perm.code)
            else:
                report.unchanged.append(perm.code)

        report.orphans = sorted(existing.keys())
        if report.orphans:
            logger.warning(
                "Permissions orphelines détectées (en DB mais absentes du code) : %s",
                ", ".join(report.orphans),
            )

        if not dry_run:
            self._log_platform_audit(
                action="PERMISSIONS_SYNCED",
                actor_id=actor_id,
                payload_after={
                    "created": report.created,
                    "updated": report.updated,
                    "orphans": report.orphans,
                },
            )

        logger.info("Synchronisation des permissions terminée : %s", report.summary())
        return report

    @staticmethod
    def _needs_update(db_perm, registry_perm: PermissionDef) -> bool:
        return (
            db_perm.resource != registry_perm.resource
            or db_perm.action != registry_perm.action
            or db_perm.platform_only != registry_perm.platform_only
            or (db_perm.description or "") != (registry_perm.description or "")
        )

    def list_active(
        self,
        *,
        actor=None,
        organization_id: Optional[uuid.UUID] = None,
        resource: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> PaginatedResult[PermissionDTO]:
        """
        Liste paginée des permissions actives hors `platform_only` pour la création de rôle (P1 — T6).
        Si `actor` est fourni, vérifie la permission `iam.roles.read` sur l'organisation cible.
        """
        from apps.iam.models import Permission as PermissionModel
        from apps.iam.services.authorization import ScopedAuthorizer
        from apps.iam.services.organization import organization_service

        if actor is not None:
            target_org = organization_service.resolve_target_organization(
                actor=actor,
                organization_id=organization_id,
            )
            ScopedAuthorizer(user=actor, target=target_org).require("iam.roles.read")

        qs = PermissionModel.objects.filter(is_active=True, platform_only=False)
        if resource:
            qs = qs.filter(resource=resource)
        qs = qs.order_by("code")
        return paginate_queryset(qs, PermissionDTO, page, per_page)

    def list_platform_permissions(
        self,
        *,
        platform_only: Optional[bool] = None,
        include_inactive: bool = False,
        page: int = 1,
        per_page: int = 20,
    ) -> PaginatedResult[PermissionDTO]:
        """Liste paginée des permissions pour les superutilisateurs (PL1 — T6)."""
        from apps.iam.models import Permission as PermissionModel

        qs = PermissionModel.objects.all()
        if not include_inactive:
            qs = qs.filter(is_active=True)
        if platform_only is not None:
            qs = qs.filter(platform_only=platform_only)
        qs = qs.order_by("code")
        return paginate_queryset(qs, PermissionDTO, page, per_page)

    def get_by_code(self, code: str) -> PermissionDTO:
        from apps.iam.models import Permission as PermissionModel

        perm = PermissionModel.objects.filter(code=code).first()
        if perm is None:
            raise NotFoundError(f"Permission introuvable : {code}")
        return PermissionDTO.from_model(perm)

    def exists_in_db(self, code: str) -> bool:
        from apps.iam.models import Permission as PermissionModel

        return PermissionModel.objects.filter(code=code).exists()

    @transaction.atomic
    def deactivate(self, code: str, *, actor_id: Optional[uuid.UUID] = None) -> PermissionDTO:
        """Désactive une permission avec effet immédiat et audit (PL3 — T6)."""
        from apps.iam.models import Permission as PermissionModel

        perm = PermissionModel.objects.filter(code=code).first()
        if perm is None:
            raise NotFoundError(f"Permission introuvable : {code}")

        before_dto = PermissionDTO.from_model(perm)
        if perm.is_active:
            perm.is_active = False
            perm.save(update_fields=["is_active"])

        after_dto = PermissionDTO.from_model(perm)
        self._log_platform_audit(
            action="PERMISSION_DEACTIVATED",
            actor_id=actor_id,
            entity_id=perm.id,
            payload_before=before_dto.model_dump(mode="json"),
            payload_after=after_dto.model_dump(mode="json"),
        )
        return after_dto

    @transaction.atomic
    def reactivate(self, code: str, *, actor_id: Optional[uuid.UUID] = None) -> PermissionDTO:
        """Réactive une permission précédemment désactivée avec audit (PL4 — T6)."""
        from apps.iam.models import Permission as PermissionModel

        perm = PermissionModel.objects.filter(code=code).first()
        if perm is None:
            raise NotFoundError(f"Permission introuvable : {code}")

        before_dto = PermissionDTO.from_model(perm)
        if not perm.is_active:
            perm.is_active = True
            perm.save(update_fields=["is_active"])

        after_dto = PermissionDTO.from_model(perm)
        self._log_platform_audit(
            action="PERMISSION_REACTIVATED",
            actor_id=actor_id,
            entity_id=perm.id,
            payload_before=before_dto.model_dump(mode="json"),
            payload_after=after_dto.model_dump(mode="json"),
        )
        return after_dto

    @staticmethod
    def _log_platform_audit(
        *,
        action: str,
        actor_id: Optional[uuid.UUID] = None,
        entity_id: Optional[uuid.UUID] = None,
        payload_before: Optional[dict] = None,
        payload_after: Optional[dict] = None,
    ) -> None:
        org_id = get_current_organization_id()
        if org_id is None:
            first_org = Organization.objects.order_by("created_at").only("id").first()
            org_id = first_org.id if first_org else None

        if org_id is not None:
            audit_service.log_action(
                action=action,
                organization_id=org_id,
                user_id=actor_id or get_current_user_id(),
                entity="Permission",
                entity_id=entity_id or org_id,
                payload_before=payload_before,
                payload_after=payload_after,
                ip_address=get_current_ip_address(),
                user_agent=get_current_user_agent(),
            )


# Alias conservant la compatibilité avec la commande `manage.py sync_permissions`
PermissionService = PermissionSyncService
permission_sync_service = PermissionSyncService()