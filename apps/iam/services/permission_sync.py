# apps/iam/services/permission_sync.py
"""
Gestion et synchronisation du catalogue de permissions.
Assure la réconciliation entre le `PermissionRegistry` en mémoire et la base de données.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from django.db import transaction
from django.db.models import QuerySet

from apps.core.permissions.base import Permission as PermissionDef
from apps.core.permissions.base import PermissionRegistry

logger = logging.getLogger(__name__)


@dataclass
class SyncReport:
    """Rapport d'exécution de la synchronisation des permissions."""

    created: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    orphans: list[str] = field(default_factory=list)

    def summary(self) -> str:
        return (
            f"created={len(self.created)} "
            f"updated={len(self.updated)} "
            f"unchanged={len(self.unchanged)} "
            f"orphans={len(self.orphans)}"
        )


class PermissionSyncService:
    """Service d'orchestration des permissions."""

    @transaction.atomic
    def sync_all(self, *, dry_run: bool = False) -> SyncReport:
        """
        Synchronise le registre mémoire avec la base de données.
        Les permissions manquantes sont créées, les existantes sont mises à jour.
        Les permissions orphelines (en DB, absentes du code) sont rapportées mais conservées.
        """
        # Lazy import pour éviter les dépendances circulaires au démarrage
        from apps.iam.models import Permission as PermissionModel

        registered = PermissionRegistry.get_all()
        existing: dict[str, PermissionModel] = {
            p.code: p for p in PermissionModel.objects.all()
        }
        report = SyncReport()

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

    def list_active(self) -> QuerySet:
        from apps.iam.models import Permission as PermissionModel
        return PermissionModel.objects.filter(is_active=True).order_by("code")

    def list_platform_only(self) -> QuerySet:
        from apps.iam.models import Permission as PermissionModel
        return (
            PermissionModel.objects
            .filter(platform_only=True, is_active=True)
            .order_by("code")
        )

    def get_by_code(self, code: str):
        from apps.iam.models import Permission as PermissionModel
        return PermissionModel.objects.get(code=code)

    def exists_in_db(self, code: str) -> bool:
        from apps.iam.models import Permission as PermissionModel
        return PermissionModel.objects.filter(code=code).exists()

    def deactivate(self, code: str) -> None:
        """Désactive une permission avec effet immédiat (kill-switch)."""
        from apps.iam.models import Permission as PermissionModel
        updated = PermissionModel.objects.filter(code=code).update(is_active=False)
        if not updated:
            raise ValueError(f"Permission introuvable : {code}")

    def reactivate(self, code: str) -> None:
        """Réactive une permission précédemment désactivée."""
        from apps.iam.models import Permission as PermissionModel
        updated = PermissionModel.objects.filter(code=code).update(is_active=True)
        if not updated:
            raise ValueError(f"Permission introuvable : {code}")