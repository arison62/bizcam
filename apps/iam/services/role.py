# apps/iam/services/role.py
"""
Service de gestion des Rôles (Profils métier), de leurs Permissions et de leurs Affectations.
"""

from __future__ import annotations

import logging
import uuid
from typing import List, Optional, Set

from django.db import transaction
from django.db.models import Max, Q
from django.utils import timezone

from apps.core.audit.services import audit_service
from apps.core.context import get_current_ip_address, get_current_user_agent
from apps.core.dtos import PaginatedResult
from apps.core.exceptions import (
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    ValidationError as BusinessValidationError,
)
from apps.core.pagination import paginate_queryset
from apps.iam.auth.session_cache import session_cache
from apps.iam.dto.role import (
    AssignRoleDTO,
    CreateRoleDTO,
    RoleAssignmentDTO,
    RoleDTO,
    RoleDetailDTO,
    UpdateAssignmentDTO,
    UpdateRoleDTO,
)
from apps.iam.events import IAMEventType, emit_role_assignment_event, emit_role_event
from apps.iam.models.membership import Membership
from apps.iam.models.organization import Organization
from apps.iam.models.permission import Permission
from apps.iam.models.role import Role, RolePermission
from apps.iam.models.role_assignment import RoleAssignment
from apps.iam.models.user import User
from apps.iam.services.authorization import ScopedAuthorizer
from apps.iam.services.hierarchy import lineage_of
from apps.iam.services.organization import OrganizationService

logger = logging.getLogger(__name__)


class RoleService:
    """Service applicatif de gestion des rôles (profils métier) et des affectations."""

    def __init__(self, org_service: Optional[OrganizationService] = None) -> None:
        self._org_service = org_service or OrganizationService()

    # ==========================================================================
    # 1. Création, Modification, Désactivation et Lecture de Rôles (R1–R5)
    # ==========================================================================

    @transaction.atomic
    def create_role(self, *, actor: User, data: CreateRoleDTO) -> RoleDetailDTO:
        """Crée un rôle métier avec une liste explicite de permissions (R2)."""
        target_org = self._org_service.resolve_target_organization(
            actor=actor,
            organization_id=data.organization_id,
        )
        ip_address = data.ip_address or get_current_ip_address()
        user_agent = data.user_agent or get_current_user_agent()

        auth = ScopedAuthorizer(user=actor, target=target_org)
        auth.require("iam.roles.create", ip_address=ip_address, user_agent=user_agent)
        auth.require("iam.roles.delegate", ip_address=ip_address, user_agent=user_agent)

        if Role.objects.filter(organization_id=target_org.root_id, name__iexact=data.name).exists():
            raise ConflictError(f"Un rôle nommé '{data.name}' existe déjà dans cette organisation.")

        actor_max_rank, actor_perm_ids = self._get_actor_authority(actor=actor, target_org=target_org)
        if data.rank >= actor_max_rank:
            raise PermissionDeniedError(
                f"Vous ne pouvez pas créer un rôle avec un rang ({data.rank}) "
                f"égal ou supérieur au vôtre ({actor_max_rank}) sur cette organisation."
            )

        permissions = self._resolve_and_validate_permissions(
            permission_codes=data.permission_codes,
            actor_perm_ids=actor_perm_ids,
            is_superuser=actor.is_superuser,
        )

        role = Role.objects.create(
            organization_id=target_org.root_id,
            name=data.name,
            description=data.description,
            rank=data.rank,
            is_system=False,
            is_active=True,
            created_by_id=actor.id,
        )

        RolePermission.objects.bulk_create(
            [RolePermission(role_id=role.id, permission_id=p.id) for p in permissions]
        )

        result = RoleDetailDTO.from_model(role)
        audit_service.log_action(
            action="ROLE_CREATED",
            organization_id=target_org.root_id,
            user_id=actor.id,
            entity="Role",
            entity_id=role.id,
            payload_after=result.model_dump(mode="json"),
            ip_address=ip_address,
            user_agent=user_agent,
        )
        emit_role_event(
            result,
            organization_id=target_org.root_id,
            event_type=IAMEventType.ROLE_CREATED,
        )
        return result

    @transaction.atomic
    def update_role(self, *, actor: User, role_id: uuid.UUID, data: UpdateRoleDTO) -> RoleDetailDTO:
        """Modifie un rôle personnalisé et/ou ses permissions (R4)."""
        target_org = self._org_service.resolve_target_organization(
            actor=actor,
            organization_id=data.organization_id,
        )
        ip_address = data.ip_address or get_current_ip_address()
        user_agent = data.user_agent or get_current_user_agent()

        role = (
            Role.objects.filter(id=role_id, is_active=True)
            .filter(Q(organization__isnull=True) | Q(organization_id=target_org.root_id))
            .first()
        )
        if role is None:
            raise NotFoundError("Rôle introuvable dans cette organisation.")
        if role.is_system:
            raise PermissionDeniedError("Les rôles système ne peuvent pas être modifiés.")

        auth = ScopedAuthorizer(user=actor, target=target_org)
        auth.require("iam.roles.update", ip_address=ip_address, user_agent=user_agent)

        actor_max_rank, actor_perm_ids = self._get_actor_authority(actor=actor, target_org=target_org)
        if role.rank >= actor_max_rank:
            raise PermissionDeniedError("Vous ne pouvez pas modifier un rôle de rang égal ou supérieur au vôtre.")

        before_dto = RoleDetailDTO.from_model(role)
        updated_fields: List[str] = []

        if data.name is not None and data.name != role.name:
            if (
                Role.objects.filter(organization_id=target_org.root_id, name__iexact=data.name)
                .exclude(id=role.id)
                .exists()
            ):
                raise ConflictError(f"Un rôle nommé '{data.name}' existe déjà.")
            role.name = data.name
            updated_fields.append("name")

        if data.description is not None and data.description != role.description:
            role.description = data.description
            updated_fields.append("description")

        if data.rank is not None and data.rank != role.rank:
            if data.rank >= actor_max_rank:
                raise PermissionDeniedError(
                    f"Le nouveau rang ({data.rank}) doit être strictement inférieur au vôtre ({actor_max_rank})."
                )
            role.rank = data.rank
            updated_fields.append("rank")

        if updated_fields:
            updated_fields.append("updated_at")
            role.save(update_fields=updated_fields)

        if data.permission_codes is not None:
            auth.require("iam.roles.delegate", ip_address=ip_address, user_agent=user_agent)
            permissions = self._resolve_and_validate_permissions(
                permission_codes=data.permission_codes,
                actor_perm_ids=actor_perm_ids,
                is_superuser=actor.is_superuser,
            )
            target_perm_ids = {p.id for p in permissions}
            RolePermission.objects.filter(role=role).exclude(permission_id__in=target_perm_ids).delete()
            existing_perm_ids = set(
                RolePermission.objects.filter(role=role).values_list("permission_id", flat=True)
            )
            to_add = [
                RolePermission(role_id=role.id, permission_id=pid)
                for pid in target_perm_ids
                if pid not in existing_perm_ids
            ]
            if to_add:
                RolePermission.objects.bulk_create(to_add)

        after_dto = RoleDetailDTO.from_model(role)
        audit_service.log_action(
            action="ROLE_UPDATED",
            organization_id=target_org.root_id,
            user_id=actor.id,
            entity="Role",
            entity_id=role.id,
            payload_before=before_dto.model_dump(mode="json"),
            payload_after=after_dto.model_dump(mode="json"),
            ip_address=ip_address,
            user_agent=user_agent,
        )
        emit_role_event(
            after_dto,
            organization_id=target_org.root_id,
            event_type=IAMEventType.ROLE_UPDATED,
        )
        return after_dto

    @transaction.atomic
    def deactivate_role(
        self,
        *,
        actor: User,
        role_id: uuid.UUID,
        organization_id: Optional[uuid.UUID] = None,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
    ) -> RoleDTO:
        """Désactive un rôle personnalisé et révoque ses affectations actives (R5)."""
        target_org = self._org_service.resolve_target_organization(
            actor=actor,
            organization_id=organization_id,
        )
        effective_ip = ip_address or get_current_ip_address()
        effective_ua = user_agent or get_current_user_agent()

        role = (
            Role.objects.filter(id=role_id, is_active=True)
            .filter(Q(organization__isnull=True) | Q(organization_id=target_org.root_id))
            .first()
        )
        if role is None:
            raise NotFoundError("Rôle introuvable.")
        if role.is_system:
            raise PermissionDeniedError("Impossible de désactiver un rôle système.")

        auth = ScopedAuthorizer(user=actor, target=target_org)
        auth.require("iam.roles.update", ip_address=effective_ip, user_agent=effective_ua)

        actor_max_rank, _ = self._get_actor_authority(actor=actor, target_org=target_org)
        if role.rank >= actor_max_rank:
            raise PermissionDeniedError("Rang insuffisant pour désactiver ce rôle.")

        affected_user_ids = list(
            RoleAssignment.objects.active()
            .filter(role=role)
            .values_list("membership__user_id", flat=True)
        )

        now = timezone.now()
        role.is_active = False
        role.save(update_fields=["is_active", "updated_at"])
        RoleAssignment.objects.active().filter(role=role).update(revoked_at=now)

        if affected_user_ids:
            transaction.on_commit(
                lambda: session_cache.clear_users_accessible_orgs(affected_user_ids)
            )

        result = RoleDTO.from_model(role)
        audit_service.log_action(
            action="ROLE_DEACTIVATED",
            organization_id=target_org.root_id,
            user_id=actor.id,
            entity="Role",
            entity_id=role.id,
            payload_after=result.model_dump(mode="json"),
            ip_address=effective_ip,
            user_agent=effective_ua,
        )
        emit_role_event(
            result,
            organization_id=target_org.root_id,
            event_type=IAMEventType.ROLE_DEACTIVATED,
        )
        return result

    def get_role(
        self,
        *,
        actor: User,
        role_id: uuid.UUID,
        organization_id: Optional[uuid.UUID] = None,
    ) -> RoleDetailDTO:
        """Consulte le détail d'un rôle et ses permissions (R3)."""
        target_org = self._org_service.resolve_target_organization(
            actor=actor,
            organization_id=organization_id,
        )
        auth = ScopedAuthorizer(user=actor, target=target_org)
        auth.require("iam.roles.read")

        role = (
            Role.objects.filter(id=role_id, is_active=True)
            .filter(Q(organization__isnull=True) | Q(organization_id=target_org.root_id))
            .first()
        )
        if role is None:
            raise NotFoundError("Rôle introuvable.")
        return RoleDetailDTO.from_model(role)

    def list_available_roles(
        self,
        *,
        actor: User,
        organization_id: Optional[uuid.UUID] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> PaginatedResult[RoleDTO]:
        """Liste paginée des rôles système et personnalisés actifs du tenant (R1 — T14)."""
        target_org = self._org_service.resolve_target_organization(
            actor=actor,
            organization_id=organization_id,
        )
        auth = ScopedAuthorizer(user=actor, target=target_org)
        auth.require("iam.roles.read")

        qs = (
            Role.objects.filter(is_active=True)
            .filter(Q(organization__isnull=True) | Q(organization_id=target_org.root_id))
            .order_by("-rank", "name")
        )
        return paginate_queryset(qs, RoleDTO, page, per_page)

    # ==========================================================================
    # 2. Affectation, Modification et Révocation de Rôles (RA1–RA4)
    # ==========================================================================

    @transaction.atomic
    def assign_role(self, *, actor: User, data: AssignRoleDTO) -> RoleAssignmentDTO:
        """
        Affecte un rôle existant à une Membership (`ACTIVE` ou `INVITED` — T10)
        avec `propagate=False` par défaut (T13).
        """
        target_org = self._org_service.resolve_target_organization(
            actor=actor,
            organization_id=data.organization_id,
        )
        ip_address = data.ip_address or get_current_ip_address()
        user_agent = data.user_agent or get_current_user_agent()

        membership = (
            Membership.objects.filter(
                id=data.membership_id,
                organization_id=target_org.root_id,
                status__in=[Membership.Status.ACTIVE, Membership.Status.INVITED],
            )
            .only("id", "user_id", "organization_id", "status")
            .first()
        )
        if membership is None:
            raise NotFoundError("Membre introuvable ou inactif dans ce tenant.")

        if membership.user_id == actor.id and not actor.is_superuser:
            raise PermissionDeniedError("Vous ne pouvez pas vous auto-attribuer un rôle.")

        auth = ScopedAuthorizer(user=actor, target=target_org)
        auth.require("iam.roles.assign", ip_address=ip_address, user_agent=user_agent)
        auth.require("iam.roles.delegate", ip_address=ip_address, user_agent=user_agent)

        role = (
            Role.objects.filter(id=data.role_id, is_active=True)
            .filter(Q(organization__isnull=True) | Q(organization_id=target_org.root_id))
            .first()
        )
        if role is None:
            raise NotFoundError("Rôle introuvable ou hors de votre organisation.")

        self._assert_can_delegate_role(actor=actor, target_org=target_org, role=role)

        existing = (
            RoleAssignment.objects.active()
            .filter(membership=membership, role=role, organization=target_org)
            .first()
        )
        if existing is not None:
            raise ConflictError("Ce membre possède déjà ce rôle actif sur cette organisation.")

        assignment = RoleAssignment.objects.create(
            membership=membership,
            role=role,
            organization=target_org,
            propagate=data.propagate,
            expires_at=data.expires_at,
            created_by_id=actor.id,
        )

        member_user_id = membership.user_id
        transaction.on_commit(
            lambda: session_cache.clear_user_accessible_orgs(member_user_id)
        )

        result = RoleAssignmentDTO.from_model(assignment)
        audit_service.log_action(
            action="ROLE_ASSIGNED",
            organization_id=target_org.root_id,
            user_id=actor.id,
            entity="RoleAssignment",
            entity_id=assignment.id,
            payload_after=result.model_dump(mode="json"),
            ip_address=ip_address,
            user_agent=user_agent,
        )
        emit_role_assignment_event(
            result,
            root_organization_id=target_org.root_id,
            event_type=IAMEventType.ROLE_ASSIGNED,
        )
        return result

    @transaction.atomic
    def update_assignment(
        self,
        *,
        actor: User,
        assignment_id: uuid.UUID,
        data: UpdateAssignmentDTO,
    ) -> RoleAssignmentDTO:
        """
        Modifie une affectation de rôle par révocation + recréation (RA2 — T7).
        Gère `clear_expires_at=True` pour rendre une affectation permanente.
        """
        clear_expires = data.clear_expires_at
        if clear_expires and data.expires_at is not None:
            raise BusinessValidationError(
                "Impossible de fournir 'expires_at' lorsque 'clear_expires_at' vaut True.",
                details={"expires_at": ["Conflit avec clear_expires_at=true."]},
            )

        current = (
            RoleAssignment.objects.active()
            .select_related("membership", "role", "organization")
            .filter(id=assignment_id)
            .first()
        )
        if current is None:
            raise NotFoundError("Affectation de rôle introuvable ou déjà révoquée.")

        self.revoke_assignment(
            actor=actor,
            assignment_id=current.id,
            ip_address=data.ip_address,
            user_agent=data.user_agent,
        )

        if clear_expires:
            effective_expires_at = None
        elif data.expires_at is not None:
            effective_expires_at = data.expires_at
        else:
            effective_expires_at = current.expires_at

        return self.assign_role(
            actor=actor,
            data=AssignRoleDTO(
                membership_id=current.membership_id,
                role_id=data.role_id or current.role_id,
                organization_id=data.organization_id or current.organization_id,
                propagate=data.propagate if data.propagate is not None else current.propagate,
                expires_at=effective_expires_at,
                ip_address=data.ip_address,
                user_agent=data.user_agent,
            ),
        )

    @transaction.atomic
    def revoke_assignment(
        self,
        *,
        actor: User,
        assignment_id: uuid.UUID,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
    ) -> RoleAssignmentDTO:
        """Révoque immédiatement une affectation de rôle active (RA3 — UC-043)."""
        assignment = (
            RoleAssignment.objects.active()
            .select_related("membership", "role", "organization")
            .filter(id=assignment_id)
            .first()
        )
        if assignment is None:
            raise NotFoundError("Affectation de rôle introuvable ou déjà révoquée.")

        if assignment.membership.user_id == actor.id and not actor.is_superuser:
            raise PermissionDeniedError("Vous ne pouvez pas modifier ou révoquer vos propres rôles.")

        target_org = assignment.organization
        effective_ip = ip_address or get_current_ip_address()
        effective_ua = user_agent or get_current_user_agent()

        auth = ScopedAuthorizer(user=actor, target=target_org)
        auth.require("iam.roles.assign", ip_address=effective_ip, user_agent=effective_ua)
        auth.require("iam.roles.delegate", ip_address=effective_ip, user_agent=effective_ua)

        self._assert_can_delegate_role(actor=actor, target_org=target_org, role=assignment.role)

        assignment.revoked_at = timezone.now()
        assignment.save(update_fields=["revoked_at"])

        revoked_user_id = assignment.membership.user_id
        transaction.on_commit(
            lambda: session_cache.clear_user_accessible_orgs(revoked_user_id)
        )

        result = RoleAssignmentDTO.from_model(assignment)
        audit_service.log_action(
            action="ROLE_ASSIGNMENT_REVOKED",
            organization_id=target_org.root_id,
            user_id=actor.id,
            entity="RoleAssignment",
            entity_id=assignment.id,
            payload_after=result.model_dump(mode="json"),
            ip_address=effective_ip,
            user_agent=effective_ua,
        )
        emit_role_assignment_event(
            result,
            root_organization_id=target_org.root_id,
            event_type=IAMEventType.ROLE_REVOKED,
        )
        return result

    def list_member_assignments(
        self,
        *,
        actor: User,
        membership_id: uuid.UUID,
        organization_id: Optional[uuid.UUID] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> PaginatedResult[RoleAssignmentDTO]:
        """Liste paginée des affectations de rôles actives d'un membre (RA4 — T14)."""
        membership = Membership.objects.select_related("organization").filter(id=membership_id).first()
        if membership is None:
            raise NotFoundError("Membre introuvable.")

        target_org = self._org_service.resolve_target_organization(
            actor=actor,
            organization_id=organization_id,
        )
        if membership.organization_id != target_org.root_id:
            raise NotFoundError("Membre introuvable dans cette organisation.")

        auth = ScopedAuthorizer(user=actor, target=target_org)
        auth.require("iam.members.read")

        qs = RoleAssignment.objects.active().filter(membership=membership).order_by("-created_at")
        return paginate_queryset(qs, RoleAssignmentDTO, page, per_page)

    # ==========================================================================
    # 3. Helpers internes de Délégation & Autorité
    # ==========================================================================

    def _get_actor_authority(
        self,
        *,
        actor: User,
        target_org: Organization,
    ) -> tuple[int, Set[uuid.UUID]]:
        if actor.is_superuser:
            all_perms = set(
                Permission.objects.filter(is_active=True, platform_only=False).values_list("id", flat=True)
            )
            return (10_000, all_perms)

        actor_membership = Membership.objects.filter(
            user_id=actor.id,
            organization_id=target_org.root_id,
            status=Membership.Status.ACTIVE,
        ).first()
        if actor_membership is None:
            raise PermissionDeniedError("Vous n'êtes pas membre actif de ce tenant.")

        if target_org.parent_id is None:
            scope_filter = Q(organization_id=target_org.id)
        else:
            lineage = lineage_of(target_org.id)
            ancestor_ids = [oid for oid in lineage if oid != target_org.id]
            scope_filter = Q(organization_id=target_org.id) | Q(
                propagate=True,
                organization_id__in=ancestor_ids,
            )

        covering = (
            RoleAssignment.objects.active()
            .filter(
                membership=actor_membership,
                role__is_active=True,
                organization__is_active=True,
            )
            .filter(Q(role__organization__isnull=True) | Q(role__organization_id=target_org.root_id))
            .filter(scope_filter)
        )

        role_ids = list(covering.values_list("role_id", flat=True))
        if not role_ids:
            raise PermissionDeniedError("Aucun rôle actif ne couvre cette organisation.")

        max_rank = covering.aggregate(max_rank=Max("role__rank"))["max_rank"] or 0
        perm_ids = set(
            RolePermission.objects.filter(
                role_id__in=role_ids,
                permission__is_active=True,
                permission__platform_only=False,
            ).values_list("permission_id", flat=True)
        )
        return (max_rank, perm_ids)

    @staticmethod
    def _resolve_and_validate_permissions(
        *,
        permission_codes: List[str],
        actor_perm_ids: Set[uuid.UUID],
        is_superuser: bool,
    ) -> List[Permission]:
        unique_codes = set(permission_codes)
        permissions = list(
            Permission.objects.filter(code__in=unique_codes, is_active=True, platform_only=False)
        )
        if len(permissions) != len(unique_codes):
            found = {p.code for p in permissions}
            missing = sorted(unique_codes - found)
            raise BusinessValidationError(
                "Certaines permissions sont invalides, inactives ou réservées à la plateforme.",
                details={"invalid_permissions": missing},
            )

        if not is_superuser:
            requested_ids = {p.id for p in permissions}
            if not requested_ids.issubset(actor_perm_ids):
                raise PermissionDeniedError(
                    "Vous ne pouvez pas inclure dans un rôle des permissions que vous ne possédez pas sur cette organisation."
                )

        return permissions

    def _assert_can_delegate_role(
        self,
        *,
        actor: User,
        target_org: Organization,
        role: Role,
    ) -> None:
        actor_max_rank, actor_perm_ids = self._get_actor_authority(actor=actor, target_org=target_org)
        if role.rank >= actor_max_rank:
            raise PermissionDeniedError(
                f"Impossible de déléguer ou révoquer le rôle '{role.name}' "
                f"(rang {role.rank} >= votre rang {actor_max_rank})."
            )
        if not actor.is_superuser:
            role_perm_ids = set(
                RolePermission.objects.filter(role=role).values_list("permission_id", flat=True)
            )
            if not role_perm_ids.issubset(actor_perm_ids):
                raise PermissionDeniedError(
                    f"Le rôle '{role.name}' contient des permissions que vous ne possédez pas sur cette organisation."
                )


role_service = RoleService()