"""
Service de création d'organisations.

Il s'agit du seul point d'entrée autorisé pour instancier des organisations,
garantissant l'intégrité de la structure hiérarchique et du champ `root`.
"""

from __future__ import annotations

from django.db import transaction

from apps.core.audit.services import audit_service
from apps.iam.models.organization import Organization
from apps.iam.models.user import User


class OrganizationService:

    @transaction.atomic
    def create_root(
        self,
        *,
        name: str,
        kind: str = Organization.Kind.ROOT,
        code: str | None = None,
        country: str | None = None,
        currency: str = "XAF",
        timezone: str = "Africa/Douala",
        created_by: User | None = None,
    ) -> Organization:
        """Crée un nouveau tenant principal (racine)."""
        org = Organization(
            parent=None,
            kind=kind,
            name=name,
            code=code,
            country=country,
            currency=currency,
            timezone=timezone,
            created_by=created_by,
        )
        org.root = org  
        org.full_clean(exclude=["root"])
        org.save()

        # Trace métier : Création d'un tenant racine
        audit_service.log_action(
            action="ORGANIZATION_ROOT_CREATED",
            organization_id=org.id,
            user_id=created_by.id if created_by else None,
            entity="Organization",
            entity_id=org.id,
            payload_after={"name": org.name, "kind": org.kind, "country": org.country},
        )

        return org

    @transaction.atomic
    def create_child(
        self,
        *,
        parent: Organization,
        name: str,
        kind: str,
        code: str | None = None,
        created_by: User | None = None,
    ) -> Organization:
        """
        Crée une sous-organisation au sein d'un tenant existant.
        Le champ `root_id` est rigoureusement propagé depuis le parent.
        """
        child = Organization(
            parent=parent,
            root_id=parent.root_id,
            kind=kind,
            name=name,
            code=code,
            country=parent.country,
            currency=parent.currency,
            timezone=parent.timezone,
            created_by=created_by,
        )
        child.full_clean()
        child.save()

        # Trace métier : Création d'une sous-organisation
        audit_service.log_action(
            action="ORGANIZATION_CHILD_CREATED",
            organization_id=child.root_id,
            user_id=created_by.id if created_by else None,
            entity="Organization",
            entity_id=child.id,
            payload_after={"name": child.name, "kind": child.kind, "parent_id": str(parent.id)},
        )

        return child