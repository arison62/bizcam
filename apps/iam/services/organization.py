# apps/iam/services/organization.py
"""
Service de gestion des organisations, de la hiérarchie et de la sélection
de l'organisation courante via `apps.core.context` et `session_cache`.
"""

from __future__ import annotations

import logging
import uuid
from typing import List, Optional

from django.db import transaction
from django.db.models import Case, IntegerField, QuerySet, Value, When
from django.http import HttpRequest
from django.utils import timezone

from apps.core.audit.services import audit_service
from apps.core.context import (
    get_current_ip_address,
    get_current_organization_id,
    get_current_user_agent,
    set_current_organization_id,
)
from apps.core.dtos import PaginatedResult
from apps.core.exceptions import ConflictError, NotFoundError, PermissionDeniedError
from apps.core.pagination import paginate_queryset
from apps.iam.auth.session_cache import session_cache
from apps.iam.dto.organization import (
    CreateSubOrganizationDTO,
    OrganizationDTO,
    OrganizationSettingsDTO,
    UpdateOrganizationDTO,
)
from apps.iam.events import IAMEventType, emit_organization_event
from apps.iam.models.membership import Membership
from apps.iam.models.organization import Organization
from apps.iam.models.permission import Permission
from apps.iam.models.role import Role, RolePermission
from apps.iam.models.role_assignment import RoleAssignment
from apps.iam.models.user import User
from apps.iam.services.authorization import ScopedAuthorizer
from apps.iam.services.hierarchy import descendants_of

logger = logging.getLogger(__name__)

SESSION_ORG_KEY = "current_organization_id"
OWNER_ROLE_NAME = "OWNER"
OWNER_ROLE_RANK = 1000


class OrganizationService:
    """Service applicatif de gestion des organisations et du contexte multi-organisation."""

    # ==========================================================================
    # 1. Calcul & Cache Redis des Organisations Accessibles (RoleAssignment requis)
    # ==========================================================================

    def _compute_accessible_org_ids(self, user_id: uuid.UUID) -> set[uuid.UUID]:
        """
        Retourne les IDs de toutes les organisations effectivement actives (`is_active=True`)
        sur lesquelles `user_id` possède au moins un `RoleAssignment` actif.
        """
        cached_ids = session_cache.get_cached_accessible_org_ids(user_id)
        if cached_ids is not None:
            return cached_ids

        active_memberships = Membership.objects.filter(
            user_id=user_id,
            status=Membership.Status.ACTIVE,
            organization__is_active=True,
        ).values_list("id", flat=True)

        assignments = (
            RoleAssignment.objects.active()
            .filter(
                membership_id__in=active_memberships,
                role__is_active=True,
                organization__is_active=True,
            )
            .only("organization_id", "propagate")
        )

        accessible_ids: set[uuid.UUID] = set()
        for ra in assignments:
            if ra.propagate:
                accessible_ids.update(descendants_of(ra.organization_id))
            else:
                accessible_ids.add(ra.organization_id)

        if accessible_ids:
            accessible_ids = set(
                Organization.objects.filter(
                    id__in=accessible_ids,
                    is_active=True,
                ).values_list("id", flat=True)
            )

        session_cache.set_cached_accessible_org_ids(user_id, accessible_ids)
        return accessible_ids

    def can_access_organization_id(
        self,
        *,
        user: User,
        organization_id: uuid.UUID,
    ) -> bool:
        """Vérifie en 0 requête SQL (via Redis) que l'utilisateur a accès à `organization_id`."""
        if user.is_superuser:
            return Organization.objects.filter(
                id=organization_id,
                is_active=True,
            ).exists()

        return organization_id in self._compute_accessible_org_ids(user.id)

    def can_access_organization(self, *, user: User, target_org: Organization) -> bool:
        if not target_org.is_active:
            return False
        if user.is_superuser:
            return True
        return target_org.id in self._compute_accessible_org_ids(user.id)

    def resolve_target_organization(
        self,
        *,
        actor: User,
        organization_id: Optional[uuid.UUID] = None,
    ) -> Organization:
        """
        Résout l'organisation cible active (`is_active=True`) et vérifie que `actor` y a accès.
        """
        effective_id = organization_id or get_current_organization_id()
        if effective_id is None:
            raise PermissionDeniedError(
                "Aucune organisation active sélectionnée dans le contexte. "
                "Veuillez sélectionner une organisation."
            )

        org = Organization.objects.filter(
            id=effective_id,
            is_active=True,
        ).first()
        if org is None:
            raise NotFoundError("Organisation introuvable ou inactive.")

        if not self.can_access_organization(user=actor, target_org=org):
            raise PermissionDeniedError("Vous n'avez pas accès à cette organisation.")

        return org

    def _accessible_organizations_queryset(self, *, user: User) -> QuerySet[Organization]:
        """Construit le QuerySet trié contractuellement des organisations accessibles."""
        priority_order = (
            Case(
                When(created_by_id=user.id, then=Value(0)),
                default=Value(1),
                output_field=IntegerField(),
            ),
            Case(
                When(parent__isnull=True, then=Value(0)),
                default=Value(1),
                output_field=IntegerField(),
            ),
            "created_at",
            "name",
        )

        if user.is_superuser:
            return Organization.objects.filter(is_active=True).order_by(*priority_order)

        accessible_ids = self._compute_accessible_org_ids(user.id)
        if not accessible_ids:
            return Organization.objects.none()

        return Organization.objects.filter(
            id__in=accessible_ids,
            is_active=True,
        ).order_by(*priority_order)

    def list_accessible_organizations(
        self,
        *,
        user: User,
        page: int = 1,
        per_page: int = 20,
    ) -> PaginatedResult[OrganizationDTO]:
        """Liste paginée des organisations accessibles par l'utilisateur (M3 — T14)."""
        qs = self._accessible_organizations_queryset(user=user)
        return paginate_queryset(qs, OrganizationDTO, page, per_page)

    def resolve_default_organization_id(self, *, user: User) -> Optional[uuid.UUID]:
        """
        Résout l'organisation par défaut en 1 seule requête SQL (`.only('id').first()`) (T14).
        """
        cached_org_id = session_cache.get_user_active_organization_id(user.id)
        if cached_org_id is not None and self.can_access_organization_id(
            user=user, organization_id=cached_org_id
        ):
            return cached_org_id

        first_org = self._accessible_organizations_queryset(user=user).only("id").first()
        resolved_id = first_org.id if first_org else None
        session_cache.set_user_active_organization_id(
            user_id=user.id,
            organization_id=resolved_id,
        )
        return resolved_id

    def get_organization(
        self,
        *,
        actor: User,
        organization_id: Optional[uuid.UUID] = None,
    ) -> OrganizationDTO:
        """Consulte les détails d'une organisation (O3 — T2)."""
        org = self.resolve_target_organization(actor=actor, organization_id=organization_id)
        auth = ScopedAuthorizer(user=actor, target=org)
        auth.require("iam.organizations.read")
        return OrganizationDTO.from_model(org)

    def switch_organization(
        self,
        *,
        user: User,
        organization_id: uuid.UUID,
        request: Optional[HttpRequest] = None,
    ) -> OrganizationDTO:
        """Change l'organisation active de l'utilisateur (M5)."""
        target_org = self.resolve_target_organization(
            actor=user,
            organization_id=organization_id,
        )
        set_current_organization_id(target_org.id)
        session_cache.set_user_active_organization_id(
            user_id=user.id,
            organization_id=target_org.id,
        )
        if request is not None:
            request.organization_id = target_org.id  # type: ignore[attr-defined]
            has_bearer = request.headers.get("Authorization", "").startswith("Bearer ")
            if not has_bearer and hasattr(request, "session"):
                request.session[SESSION_ORG_KEY] = str(target_org.id)

        return OrganizationDTO.from_model(target_org)

    # ==========================================================================
    # 2. Création d'Organisations (Racine, Tenant additionnel T1 & Enfants)
    # ==========================================================================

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
        settings: Optional[OrganizationSettingsDTO] = None,
        created_by: User | None = None,
    ) -> Organization:
        """Crée l'entité organisationnelle racine."""
        org_id = uuid.uuid4()
        effective_settings = settings or OrganizationSettingsDTO()

        org = Organization(
            id=org_id,
            parent=None,
            root_id=org_id,
            kind=kind,
            name=name,
            code=code,
            country=country,
            currency=currency,
            timezone=timezone,
            settings=effective_settings.model_dump(mode="json"),
            created_by_id=created_by.id if created_by else None,
        )
        org.full_clean(exclude=["root"])
        org.save()

        dto = OrganizationDTO.from_model(org)
        audit_service.log_action(
            action="ORGANIZATION_ROOT_CREATED",
            organization_id=org.id,
            user_id=created_by.id if created_by else None,
            entity="Organization",
            entity_id=org.id,
            payload_after=dto.model_dump(mode="json"),
            ip_address=get_current_ip_address(),
            user_agent=get_current_user_agent(),
        )
        emit_organization_event(dto, event_type=IAMEventType.ORGANIZATION_CREATED)

        if get_current_organization_id() is None:
            set_current_organization_id(org.id)
        if created_by is not None:
            creator_id = created_by.id
            created_org_id = org.id
            transaction.on_commit(
                lambda: (
                    session_cache.clear_user_accessible_orgs(creator_id),
                    session_cache.set_user_active_organization_id(
                        user_id=creator_id,
                        organization_id=created_org_id,
                    ),
                )
            )

        return org

    @transaction.atomic
    def create_tenant(
        self,
        *,
        actor: User,
        name: str,
        kind: str = Organization.Kind.ROOT,
        code: str | None = None,
        country: str | None = None,
        currency: str = "XAF",
        timezone_str: str = "Africa/Douala",
        settings: Optional[OrganizationSettingsDTO] = None,
    ) -> OrganizationDTO:
        """
        Crée un nouveau tenant complet pour un utilisateur authentifié (O1 — T1) :
        1. Crée l'organisation racine (`create_root`).
        2. Crée la `Membership(ACTIVE)`.
        3. Attribue le rôle système `OWNER` (`propagate=True`).
        4. Bascule immédiatement le contexte courant et Redis sur ce nouveau tenant.
        """
        org = self.create_root(
            name=name,
            kind=kind,
            code=code,
            country=country,
            currency=currency,
            timezone=timezone_str,
            settings=settings,
            created_by=actor,
        )

        now = timezone.now()
        membership = Membership.objects.create(
            organization=org,
            user_id=actor.id,
            status=Membership.Status.ACTIVE,
            invited_at=now,
            activated_at=now,
        )

        owner_role = self.get_or_create_system_owner_role()
        RoleAssignment.objects.create(
            membership=membership,
            role=owner_role,
            organization=org,
            propagate=True,
            created_by_id=actor.id,
        )

        set_current_organization_id(org.id)
        actor_id = actor.id
        new_org_id = org.id
        transaction.on_commit(
            lambda: (
                session_cache.clear_user_accessible_orgs(actor_id),
                session_cache.set_user_active_organization_id(
                    user_id=actor_id,
                    organization_id=new_org_id,
                ),
            )
        )

        return OrganizationDTO.from_model(org)

    @staticmethod
    def get_or_create_system_owner_role() -> Role:
        """Récupère ou initialise le rôle système `OWNER` (`rank=1000`)."""
        owner_role, _ = Role.objects.get_or_create(
            organization=None,
            name=OWNER_ROLE_NAME,
            defaults={
                "description": "Propriétaire de l'organisation racine (accès complet au tenant).",
                "rank": OWNER_ROLE_RANK,
                "is_system": True,
                "is_active": True,
            },
        )

        tenant_perm_ids = list(
            Permission.objects.filter(is_active=True, platform_only=False).values_list("id", flat=True)
        )
        if tenant_perm_ids:
            existing_perm_ids = set(
                RolePermission.objects.filter(role=owner_role).values_list("permission_id", flat=True)
            )
            missing = [
                RolePermission(role_id=owner_role.id, permission_id=pid)
                for pid in tenant_perm_ids
                if pid not in existing_perm_ids
            ]
            if missing:
                RolePermission.objects.bulk_create(missing, ignore_conflicts=True)

        return owner_role

    @transaction.atomic
    def create_child(
        self,
        *,
        actor: User,
        data: CreateSubOrganizationDTO,
    ) -> OrganizationDTO:
        """Crée une sous-organisation enfant (O2 — UC-039)."""
        parent = self.resolve_target_organization(actor=actor, organization_id=data.parent_id)
        ip_address = data.ip_address or get_current_ip_address()
        user_agent = data.user_agent or get_current_user_agent()

        auth = ScopedAuthorizer(user=actor, target=parent)
        auth.require(
            "iam.organizations.create",
            ip_address=ip_address,
            user_agent=user_agent,
        )

        if data.code and Organization.objects.filter(root_id=parent.root_id, code=data.code).exists():
            raise ConflictError(f"Le code d'organisation '{data.code}' est déjà utilisé dans ce tenant.")

        child_id = uuid.uuid4()
        child = Organization(
            id=child_id,
            parent=parent,
            root_id=parent.root_id,
            kind=data.kind,
            name=data.name,
            code=data.code,
            country=parent.country,
            currency=parent.currency,
            timezone=parent.timezone,
            settings=parent.settings,
            created_by_id=actor.id,
        )
        child.full_clean()
        child.save()

        root_id = parent.root_id
        transaction.on_commit(
            lambda: self._invalidate_tenant_accessible_orgs_cache(root_organization_id=root_id)
        )

        dto = OrganizationDTO.from_model(child)
        audit_service.log_action(
            action="ORGANIZATION_CHILD_CREATED",
            organization_id=child.root_id,
            user_id=actor.id,
            entity="Organization",
            entity_id=child.id,
            payload_after=dto.model_dump(mode="json"),
            ip_address=ip_address,
            user_agent=user_agent,
        )
        emit_organization_event(dto, event_type=IAMEventType.ORGANIZATION_CREATED)
        return dto

    # ==========================================================================
    # 3. Mise à jour, Consultation hiérarchique, Désactivation & Réactivation
    # ==========================================================================

    @transaction.atomic
    def update_organization(
        self,
        *,
        actor: User,
        data: UpdateOrganizationDTO,
    ) -> OrganizationDTO:
        """Met à jour les informations et paramètres d'une organisation (O4)."""
        org = self.resolve_target_organization(actor=actor, organization_id=data.organization_id)
        ip_address = data.ip_address or get_current_ip_address()
        user_agent = data.user_agent or get_current_user_agent()

        auth = ScopedAuthorizer(user=actor, target=org)
        auth.require(
            "iam.organizations.update",
            ip_address=ip_address,
            user_agent=user_agent,
        )

        before_dto = OrganizationDTO.from_model(org)
        updated_fields: List[str] = []

        if data.name is not None and data.name != org.name:
            org.name = data.name
            updated_fields.append("name")

        if data.code is not None and data.code != org.code:
            if Organization.objects.filter(root_id=org.root_id, code=data.code).exclude(id=org.id).exists():
                raise ConflictError(f"Le code '{data.code}' est déjà utilisé dans ce tenant.")
            org.code = data.code
            updated_fields.append("code")

        if data.country is not None and data.country != org.country:
            org.country = data.country
            updated_fields.append("country")

        if data.currency is not None and data.currency != org.currency:
            org.currency = data.currency
            updated_fields.append("currency")

        if data.timezone is not None and data.timezone != org.timezone:
            org.timezone = data.timezone
            updated_fields.append("timezone")

        if data.settings is not None:
            org.settings = data.settings.model_dump(mode="json")
            updated_fields.append("settings")

        if updated_fields:
            updated_fields.append("updated_at")
            org.save(update_fields=updated_fields)

        after_dto = OrganizationDTO.from_model(org)
        audit_service.log_action(
            action="ORGANIZATION_UPDATED",
            organization_id=org.root_id,
            user_id=actor.id,
            entity="Organization",
            entity_id=org.id,
            payload_before=before_dto.model_dump(mode="json"),
            payload_after=after_dto.model_dump(mode="json"),
            ip_address=ip_address,
            user_agent=user_agent,
        )
        emit_organization_event(after_dto, event_type=IAMEventType.ORGANIZATION_UPDATED)
        return after_dto

    @transaction.atomic
    def deactivate_organization(
        self,
        *,
        actor: User,
        organization_id: Optional[uuid.UUID] = None,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
    ) -> OrganizationDTO:
        """Suspend explicitement une organisation (O5 — T16)."""
        effective_id = organization_id or get_current_organization_id()
        if effective_id is None:
            raise PermissionDeniedError("Aucune organisation cible spécifiée.")

        org = Organization.objects.filter(id=effective_id).first()
        if org is None:
            raise NotFoundError("Organisation introuvable.")

        effective_ip = ip_address or get_current_ip_address()
        effective_ua = user_agent or get_current_user_agent()

        auth = ScopedAuthorizer(user=actor, target=org, allow_inactive_target=True)
        auth.require(
            "iam.organizations.deactivate",
            ip_address=effective_ip,
            user_agent=effective_ua,
        )

        if org.status != Organization.Status.ACTIVE:
            raise ConflictError("Seule une organisation ACTIVE peut être suspendue.")

        before_dto = OrganizationDTO.from_model(org)

        org.status = Organization.Status.SUSPENDED
        org.save(update_fields=["status", "updated_at"])

        org.refresh_from_db()
        root_id = org.root_id
        transaction.on_commit(
            lambda: self._invalidate_tenant_accessible_orgs_cache(root_organization_id=root_id)
        )

        after_dto = OrganizationDTO.from_model(org)
        audit_service.log_action(
            action="ORGANIZATION_DEACTIVATED",
            organization_id=org.root_id,
            user_id=actor.id,
            entity="Organization",
            entity_id=org.id,
            payload_before=before_dto.model_dump(mode="json"),
            payload_after=after_dto.model_dump(mode="json"),
            ip_address=effective_ip,
            user_agent=effective_ua,
        )
        emit_organization_event(after_dto, event_type=IAMEventType.ORGANIZATION_DEACTIVATED)
        return after_dto

    @transaction.atomic
    def reactivate_organization(
        self,
        *,
        actor: User,
        organization_id: Optional[uuid.UUID] = None,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
    ) -> OrganizationDTO:
        """
        Réactive explicitement une organisation suspendue (O6 — T15/T16).
        Charge l'organisation sans filtrer sur `is_active=True` (puisqu'elle est suspendue)
        et vérifie que son parent direct (si existant) est actif.
        """
        effective_id = organization_id or get_current_organization_id()
        if effective_id is None:
            raise PermissionDeniedError("Aucune organisation cible spécifiée.")

        org = (
            Organization.objects.select_related("parent")
            .filter(id=effective_id)
            .first()
        )
        if org is None:
            raise NotFoundError("Organisation introuvable.")

        effective_ip = ip_address or get_current_ip_address()
        effective_ua = user_agent or get_current_user_agent()

        # Autorise l'évaluation RBAC sur la cible suspendue (via ses ancêtres actifs ou rôle direct)
        auth = ScopedAuthorizer(user=actor, target=org, allow_inactive_target=True)
        auth.require(
            "iam.organizations.reactivate",
            ip_address=effective_ip,
            user_agent=effective_ua,
        )

        if org.status != Organization.Status.SUSPENDED:
            raise ConflictError("Seule une organisation SUSPENDED peut être réactivée.")

        if org.parent is not None and not org.parent.is_active:
            raise ConflictError(
                "Impossible de réactiver cette sous-organisation tant que son organisation parente est inactive."
            )

        before_dto = OrganizationDTO.from_model(org)

        org.status = Organization.Status.ACTIVE
        org.save(update_fields=["status", "updated_at"])

        org.refresh_from_db()
        root_id = org.root_id
        transaction.on_commit(
            lambda: self._invalidate_tenant_accessible_orgs_cache(root_organization_id=root_id)
        )

        after_dto = OrganizationDTO.from_model(org)
        audit_service.log_action(
            action="ORGANIZATION_REACTIVATED",
            organization_id=org.root_id,
            user_id=actor.id,
            entity="Organization",
            entity_id=org.id,
            payload_before=before_dto.model_dump(mode="json"),
            payload_after=after_dto.model_dump(mode="json"),
            ip_address=effective_ip,
            user_agent=effective_ua,
        )
        emit_organization_event(after_dto, event_type=IAMEventType.ORGANIZATION_REACTIVATED)
        return after_dto

    def get_hierarchy(
        self,
        *,
        actor: User,
        organization_id: Optional[uuid.UUID] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> PaginatedResult[OrganizationDTO]:
        """Retourne l'arbre paginé des sous-organisations effectivement actives (O7 — T14)."""
        org = self.resolve_target_organization(actor=actor, organization_id=organization_id)

        auth = ScopedAuthorizer(user=actor, target=org)
        auth.require("iam.organizations.read")

        subtree_ids = descendants_of(org.id)
        qs = Organization.objects.filter(
            id__in=subtree_ids,
            is_active=True,
        ).order_by("created_at")
        return paginate_queryset(qs, OrganizationDTO, page, per_page)

    @staticmethod
    def _invalidate_tenant_accessible_orgs_cache(*, root_organization_id: uuid.UUID) -> None:
        """Purge le cache Redis `user_orgs` de tous les membres actifs du tenant."""
        user_ids = list(
            Membership.objects.filter(
                organization_id=root_organization_id,
                status=Membership.Status.ACTIVE,
            ).values_list("user_id", flat=True)
        )
        if user_ids:
            session_cache.clear_users_accessible_orgs(user_ids)


organization_service = OrganizationService()