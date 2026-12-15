# apps/iam/services/user.py
"""
Service de gestion des utilisateurs et des membres aligné sur la Spécification API v1 (Révision 2).
"""

from __future__ import annotations

import hashlib
import logging
import secrets
import uuid
from datetime import timedelta
from typing import List, Optional

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.core.audit.models import SecurityEvent
from apps.core.audit.services import audit_service
from apps.core.context import (
    get_current_ip_address,
    get_current_organization_id,
    get_current_session_id,
    get_current_user_agent,
    set_current_organization_id,
    set_current_user_id,
)
from apps.core.dtos import PaginatedResult
from apps.core.exceptions import (
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    ValidationError as BusinessValidationError,
)
from apps.core.pagination import paginate_queryset
from apps.iam.auth import session_lifecycle
from apps.iam.auth.session_cache import session_cache
from apps.iam.dto import membership as membership_dtos
from apps.iam.dto.membership import InviteMemberDTO, MembershipDTO
from apps.iam.dto.organization import OrganizationDTO
from apps.iam.dto.role import AssignRoleDTO, RoleAssignmentDTO
from apps.iam.dto.user import (
    ActivateUserDTO,
    ChangePasswordDTO,
    CreateEmployeeDTO,
    EmployeeResultDTO,
    PasswordResetConfirmDTO,
    PasswordResetRequestDTO,
    RegisterDTO,
    RegisterResultDTO,
    SecurityMetadataDTO,
    UpdateUserDTO,
    UserDTO,
)
from apps.iam.events import (
    IAMEventType,
    PasswordResetTokenEventDTO,
    emit_employee_provisioned,
    emit_membership_event,
    emit_password_reset_requested,
    emit_user_event,
    emit_user_registered,
)
from apps.iam.models.membership import Membership
from apps.iam.models.organization import Organization
from apps.iam.models.role_assignment import RoleAssignment
from apps.iam.models.session import PasswordResetToken
from apps.iam.models.user import User
from apps.iam.services.authorization import ScopedAuthorizer
from apps.iam.services.hierarchy import lineage_of
from apps.iam.services.organization import OrganizationService
from apps.iam.services.role import RoleService

logger = logging.getLogger(__name__)

PASSWORD_RESET_TOKEN_TTL_MINUTES = 30


class UserService:
    """Service applicatif orchestrant le cycle de vie des utilisateurs et des membres."""

    def __init__(
        self,
        *,
        org_service: Optional[OrganizationService] = None,
        role_service: Optional[RoleService] = None,
    ) -> None:
        self._org_service = org_service or OrganizationService()
        self._role_service = role_service or RoleService(org_service=self._org_service)

    # ==========================================================================
    # 1. Inscription autonome avec Organisation par défaut (A7 — UC-013 + UC-030)
    # ==========================================================================

    @transaction.atomic
    def register(self, data: RegisterDTO) -> RegisterResultDTO:
        """
        Crée un compte utilisateur, génère son organisation racine par défaut,
        active sa Membership et lui attribue le rôle système `OWNER` (`propagate=True`).
        """
        self._assert_unique_identifiers(email=data.email, phone=data.phone)
        ip_address = data.ip_address or get_current_ip_address()
        user_agent = data.user_agent or get_current_user_agent()

        user = User(
            email=data.email,
            phone=data.phone,
            first_name=data.first_name,
            last_name=data.last_name,
            is_active=True,
        )
        self._validate_user_password(raw_password=data.password, user=user)
        user.set_password(data.password)
        user.save()

        org_name = (
            getattr(data, "organization_name", None)
            or getattr(data, "default_org_name", None)
            or f"Organisation de {user.full_name}"
        )

        organization = self._org_service.create_root(
            name=org_name,
            kind=Organization.Kind.ROOT,
            code=data.organization_code,
            country=data.country,
            currency=data.currency,
            timezone=data.timezone,
            created_by=user,
        )

        now = timezone.now()
        membership = Membership.objects.create(
            organization=organization,
            user=user,
            status=Membership.Status.ACTIVE,
            invited_at=now,
            activated_at=now,
        )

        owner_role = self._org_service.get_or_create_system_owner_role()
        assignment = RoleAssignment.objects.create(
            membership=membership,
            role=owner_role,
            organization=organization,
            propagate=True,
            created_by_id=user.id,
        )

        set_current_user_id(user.id)
        set_current_organization_id(organization.id)
        session_cache.set_cached_accessible_org_ids(user.id, {organization.id})
        session_cache.set_user_active_organization_id(
            user_id=user.id,
            organization_id=organization.id,
        )

        result = RegisterResultDTO(
            user=UserDTO.from_model(user),
            organization=OrganizationDTO.from_model(organization),
            membership=MembershipDTO.from_model(membership),
            role_assignment=RoleAssignmentDTO.from_model(assignment),
        )

        audit_service.log_action(
            action="USER_REGISTERED",
            organization_id=organization.id,
            user_id=user.id,
            entity="User",
            entity_id=user.id,
            payload_after=result.model_dump(mode="json"),
            ip_address=ip_address,
            user_agent=user_agent,
        )

        emit_user_registered(result)
        return result

    # ==========================================================================
    # 2. Création d'un compte Employé par l'Employeur (MB2 — T9, T13)
    # ==========================================================================

    @transaction.atomic
    def create_employee(self, *, actor: User, data: CreateEmployeeDTO) -> EmployeeResultDTO:
        """Crée un compte utilisateur pour un employé et lui affecte ses rôles sur `target_org`."""
        target_org = self._org_service.resolve_target_organization(
            actor=actor,
            organization_id=data.organization_id,
        )
        ip_address = data.ip_address or get_current_ip_address()
        user_agent = data.user_agent or get_current_user_agent()

        auth = ScopedAuthorizer(user=actor, target=target_org)
        auth.require(
            "iam.members.create",
            ip_address=ip_address,
            user_agent=user_agent,
        )

        self._assert_unique_identifiers(email=data.email, phone=data.phone)

        employee = User(
            email=data.email,
            phone=data.phone,
            first_name=data.first_name,
            last_name=data.last_name,
            is_active=True,
        )
        self._validate_user_password(raw_password=data.password, user=employee)
        employee.set_password(data.password)
        employee.save()

        now = timezone.now()
        membership = Membership.objects.create(
            organization_id=target_org.root_id,
            user=employee,
            status=Membership.Status.ACTIVE,
            invited_at=now,
            activated_at=now,
        )

        assignments: List[RoleAssignmentDTO] = [
            self._role_service.assign_role(
                actor=actor,
                data=AssignRoleDTO(
                    membership_id=membership.id,
                    role_id=role_id,
                    organization_id=target_org.id,
                    propagate=data.propagate,
                    expires_at=data.expires_at,
                    ip_address=ip_address,
                    user_agent=user_agent,
                ),
            )
            for role_id in data.role_ids
        ]

        session_cache.clear_user_accessible_orgs(employee.id)
        session_cache.set_user_active_organization_id(
            user_id=employee.id,
            organization_id=target_org.id,
        )

        result = EmployeeResultDTO(
            user=UserDTO.from_model(employee),
            membership=MembershipDTO.from_model(membership),
            role_assignments=assignments,
        )

        audit_service.log_action(
            action="EMPLOYEE_PROVISIONED",
            organization_id=target_org.root_id,
            user_id=actor.id,
            entity="User",
            entity_id=employee.id,
            payload_after=result.model_dump(mode="json"),
            ip_address=ip_address,
            user_agent=user_agent,
        )

        emit_employee_provisioned(result, root_organization_id=target_org.root_id)
        return result

    # ==========================================================================
    # 3. Invitation, Acceptation, Révocation et Liste des Membres (MB1, MB3, MB4, M6, M7)
    # ==========================================================================

    @transaction.atomic
    def invite_member(self, *, actor: User, data: InviteMemberDTO) -> EmployeeResultDTO:
        """
        Invite un utilisateur existant par `identifier` (email/téléphone — T5)
        et crée directement la `Membership` en statut `INVITED` (T10).
        """
        target_org = self._org_service.resolve_target_organization(
            actor=actor,
            organization_id=data.organization_id,
        )
        ip_address = data.ip_address or get_current_ip_address()
        user_agent = data.user_agent or get_current_user_agent()

        auth = ScopedAuthorizer(user=actor, target=target_org)
        auth.require("iam.members.create", ip_address=ip_address, user_agent=user_agent)

        identifier = getattr(data, "identifier", None)
        if identifier:
            invited_user = (
                User.objects.filter(is_active=True)
                .filter(Q(email__iexact=identifier) | Q(phone=identifier))
                .first()
            )
        else:
            invited_user = User.objects.filter(
                id=getattr(data, "user_id", None), is_active=True
            ).first()

        if invited_user is None:
            raise NotFoundError("Utilisateur introuvable ou inactif.")

        if Membership.objects.filter(
            organization_id=target_org.root_id,
            user=invited_user,
            status__in=[Membership.Status.ACTIVE, Membership.Status.INVITED],
        ).exists():
            raise ConflictError("Cet utilisateur est déjà membre ou invité dans cette organisation.")

        now = timezone.now()
        membership, _ = Membership.objects.update_or_create(
            organization_id=target_org.root_id,
            user=invited_user,
            defaults={
                "status": Membership.Status.INVITED,
                "invited_at": now,
                "activated_at": None,
                "revoked_at": None,
            },
        )

        # Supprime d'éventuelles anciennes affectations si le membre avait été révoqué par le passé
        RoleAssignment.objects.active().filter(membership=membership).update(revoked_at=now)

        assignments: List[RoleAssignmentDTO] = [
            self._role_service.assign_role(
                actor=actor,
                data=AssignRoleDTO(
                    membership_id=membership.id,
                    role_id=role_id,
                    organization_id=target_org.id,
                    propagate=data.propagate,
                    expires_at=data.expires_at,
                    ip_address=ip_address,
                    user_agent=user_agent,
                ),
            )
            for role_id in data.role_ids
        ]

        session_cache.clear_user_accessible_orgs(invited_user.id)

        result = EmployeeResultDTO(
            user=UserDTO.from_model(invited_user),
            membership=MembershipDTO.from_model(membership),
            role_assignments=assignments,
        )

        audit_service.log_action(
            action="MEMBER_INVITED",
            organization_id=target_org.root_id,
            user_id=actor.id,
            entity="Membership",
            entity_id=membership.id,
            payload_after=result.model_dump(mode="json"),
            ip_address=ip_address,
            user_agent=user_agent,
        )
        emit_membership_event(result.membership, event_type=IAMEventType.MEMBER_INVITED)
        return result

    def list_pending_invitations(
        self,
        *,
        user: User,
        page: int = 1,
        per_page: int = 20,
    ) -> PaginatedResult[MembershipDTO]:
        """Liste paginée des invitations en attente pour l'utilisateur courant (M6 — T3)."""
        qs = (
            Membership.objects.select_related("organization")
            .filter(
                user_id=user.id,
                status=Membership.Status.INVITED,
                organization__is_active=True,
            )
            .order_by("-invited_at")
        )
        return paginate_queryset(qs, MembershipDTO, page, per_page)

    @transaction.atomic
    def accept_invitation(
        self,
        *,
        user: User,
        membership_id: uuid.UUID,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
    ) -> MembershipDTO:
        """Accepte une invitation en attente (M7 — UC-034, idempotent)."""
        membership = (
            Membership.objects.select_related("organization")
            .filter(id=membership_id, user_id=user.id)
            .first()
        )
        if membership is None:
            raise NotFoundError("Invitation introuvable.")

        if membership.status == Membership.Status.ACTIVE:
            return MembershipDTO.from_model(membership)

        if membership.status != Membership.Status.INVITED or not membership.organization.is_active:
            raise ConflictError("Cette invitation n'est plus valide.")

        membership.status = Membership.Status.ACTIVE
        membership.activated_at = timezone.now()
        membership.save(update_fields=["status", "activated_at", "updated_at"])

        session_cache.clear_user_accessible_orgs(user.id)

        dto = MembershipDTO.from_model(membership)
        audit_service.log_action(
            action="MEMBER_INVITATION_ACCEPTED",
            organization_id=membership.organization_id,
            user_id=user.id,
            entity="Membership",
            entity_id=membership.id,
            payload_after=dto.model_dump(mode="json"),
            ip_address=ip_address or get_current_ip_address(),
            user_agent=user_agent or get_current_user_agent(),
        )
        emit_membership_event(dto, event_type=IAMEventType.MEMBER_ACTIVATED)
        return dto

    @transaction.atomic
    def revoke_membership(
        self,
        *,
        actor: User,
        membership_id: uuid.UUID,
        organization_id: Optional[uuid.UUID] = None,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
    ) -> MembershipDTO:
        """
        Révoque un membre, désactive ses affectations de rôle, purge son cache
        d'organisations accessibles et coupe toutes ses sessions (MB4 — T12).
        """
        target_org = self._org_service.resolve_target_organization(
            actor=actor,
            organization_id=organization_id,
        )
        effective_ip = ip_address or get_current_ip_address()
        effective_ua = user_agent or get_current_user_agent()

        auth = ScopedAuthorizer(user=actor, target=target_org)
        auth.require("iam.members.revoke", ip_address=effective_ip, user_agent=effective_ua)

        membership = (
            Membership.objects.filter(id=membership_id, organization_id=target_org.root_id)
            .first()
        )
        if membership is None:
            raise NotFoundError("Membre introuvable dans cette organisation.")

        if membership.user_id == actor.id:
            raise PermissionDeniedError("Vous ne pouvez pas révoquer votre propre appartenance.")

        actor_max_rank, _ = self._role_service._get_actor_authority(actor=actor, target_org=target_org)
        target_assignments = (
            RoleAssignment.objects.active()
            .filter(membership=membership)
            .select_related("role")
        )
        for ra in target_assignments:
            if ra.role.rank >= actor_max_rank and not actor.is_superuser:
                raise PermissionDeniedError(
                    f"Impossible de révoquer un membre possédant le rôle '{ra.role.name}'."
                )

        now = timezone.now()
        RoleAssignment.objects.active().filter(membership=membership).update(revoked_at=now)
        membership.status = Membership.Status.REVOKED
        membership.revoked_at = now
        membership.save(update_fields=["status", "revoked_at", "updated_at"])

        session_cache.clear_user_accessible_orgs(membership.user_id)
        self._revoke_user_sessions(membership.user_id)

        dto = MembershipDTO.from_model(membership)
        audit_service.log_action(
            action="MEMBER_REVOKED",
            organization_id=target_org.root_id,
            user_id=actor.id,
            entity="Membership",
            entity_id=membership.id,
            payload_after=dto.model_dump(mode="json"),
            ip_address=effective_ip,
            user_agent=effective_ua,
        )
        emit_membership_event(dto, event_type=IAMEventType.MEMBER_REVOKED)
        return dto

    def list_members(
        self,
        *,
        actor: User,
        organization_id: Optional[uuid.UUID] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> PaginatedResult:
        """
        Liste paginée des membres ayant accès à l'organisation cible avec `select_related("user")` (MB1 — T4).
        Utilise `MemberDTO` s'il est défini dans `dto/membership.py`, sinon `MembershipDTO`.
        """
        target_org = self._org_service.resolve_target_organization(
            actor=actor,
            organization_id=organization_id,
        )
        auth = ScopedAuthorizer(user=actor, target=target_org)
        auth.require("iam.members.read")

        if target_org.parent_id is None:
            qs = (
                Membership.objects.select_related("user")
                .filter(organization_id=target_org.id)
                .order_by("-created_at")
            )
        else:
            lineage = lineage_of(target_org.id)
            ancestor_ids = [oid for oid in lineage if oid != target_org.id]
            member_ids = (
                RoleAssignment.objects.active()
                .filter(
                    role__is_active=True,
                    organization__is_active=True,
                )
                .filter(
                    Q(organization_id=target_org.id)
                    | Q(propagate=True, organization_id__in=ancestor_ids)
                )
                .values_list("membership_id", flat=True)
            )
            qs = (
                Membership.objects.select_related("user")
                .filter(id__in=member_ids)
                .order_by("-created_at")
            )

        dto_cls = getattr(membership_dtos, "MemberDTO", MembershipDTO)
        return paginate_queryset(qs, dto_cls, page, per_page)

    # ==========================================================================
    # 4. Activation, Profil Utilisateur (M1, M2 — UC-014, UC-027, UC-028)
    # ==========================================================================

    @transaction.atomic
    def activate_user(self, data: ActivateUserDTO) -> UserDTO:
        """Active un compte utilisateur en attente d'activation (interne — T8)."""
        user = User.objects.filter(id=data.user_id).first()
        if user is None:
            raise NotFoundError("Utilisateur introuvable.")

        if not user.is_active:
            user.is_active = True
            user.save(update_fields=["is_active", "updated_at"])

        org_id = self._resolve_audit_organization_id(user=user, fallback_org_id=data.organization_id)
        dto = UserDTO.from_model(user)

        if org_id is not None:
            audit_service.log_action(
                action="USER_ACTIVATED",
                organization_id=org_id,
                user_id=user.id,
                entity="User",
                entity_id=user.id,
                payload_after=dto.model_dump(mode="json"),
                ip_address=data.ip_address or get_current_ip_address(),
                user_agent=data.user_agent or get_current_user_agent(),
            )
            emit_user_event(dto, organization_id=org_id, event_type=IAMEventType.USER_ACTIVATED)

        return dto

    def get_profile(self, *, user: User) -> UserDTO:
        """Retourne le profil complet de l'utilisateur connecté (M1)."""
        if not user.password:
            user = User.objects.get(id=user.id)
        return UserDTO.from_model(user)

    @transaction.atomic
    def update_profile(self, *, user: User, data: UpdateUserDTO) -> UserDTO:
        """Met à jour les informations du profil de l'utilisateur connecté (M2)."""
        if not user.password:
            user = User.objects.get(id=user.id)

        before_dto = UserDTO.from_model(user)
        updated_fields: List[str] = []

        if data.first_name is not None and data.first_name != user.first_name:
            user.first_name = data.first_name
            updated_fields.append("first_name")

        if data.last_name is not None and data.last_name != user.last_name:
            user.last_name = data.last_name
            updated_fields.append("last_name")

        if data.phone is not None and data.phone != user.phone:
            if User.objects.filter(phone=data.phone).exclude(id=user.id).exists():
                raise ConflictError("Ce numéro de téléphone est déjà utilisé par un autre compte.")
            user.phone = data.phone
            updated_fields.append("phone")

        if data.avatar_file_id is not None and data.avatar_file_id != user.avatar_file_id:
            user.avatar_file_id = data.avatar_file_id
            updated_fields.append("avatar_file_id")

        if updated_fields:
            updated_fields.append("updated_at")
            user.save(update_fields=updated_fields)

        after_dto = UserDTO.from_model(user)
        org_id = self._resolve_audit_organization_id(user=user)
        if org_id is not None and updated_fields:
            audit_service.log_action(
                action="USER_PROFILE_UPDATED",
                organization_id=org_id,
                user_id=user.id,
                entity="User",
                entity_id=user.id,
                payload_before=before_dto.model_dump(mode="json"),
                payload_after=after_dto.model_dump(mode="json"),
                ip_address=data.ip_address or get_current_ip_address(),
                user_agent=data.user_agent or get_current_user_agent(),
            )
            emit_user_event(after_dto, organization_id=org_id, event_type=IAMEventType.USER_UPDATED)

        return after_dto

    # ==========================================================================
    # 5. Mot de passe & Réinitialisation (A8, A9, A10 — T11)
    # ==========================================================================

    @transaction.atomic
    def change_password(self, *, user: User, data: ChangePasswordDTO) -> UserDTO:
        """Change le mot de passe de l'utilisateur authentifié (A10 — T11)."""
        if not user.password:
            user = User.objects.get(id=user.id)

        if not user.check_password(data.current_password):
            raise BusinessValidationError(
                "Le mot de passe actuel est incorrect.",
                details={"current_password": ["Le mot de passe actuel est incorrect."]},
            )

        self._validate_user_password(raw_password=data.new_password, user=user)
        user.set_password(data.new_password)
        user.save(update_fields=["password", "updated_at"])

        revoked_count = 0
        if data.revoke_other_sessions:
            current_sid = data.current_session_id or get_current_session_id()
            revoked_count = self._revoke_user_sessions(
                user.id,
                exclude_session_id=current_sid,
            )

        org_id = self._resolve_audit_organization_id(user=user)
        sec_meta = SecurityMetadataDTO(
            sessions_revoked=revoked_count,
            via_reset_token=False,
            target_organization_id=org_id,
        )
        audit_service.log_security_event(
            event_type=SecurityEvent.EventType.PASSWORD_CHANGED,
            organization_id=org_id,
            user_id=user.id,
            ip_address=data.ip_address or get_current_ip_address(),
            user_agent=data.user_agent or get_current_user_agent(),
            metadata=sec_meta.model_dump(mode="json"),
        )

        dto = UserDTO.from_model(user)
        if org_id is not None:
            emit_user_event(dto, organization_id=org_id, event_type=IAMEventType.PASSWORD_CHANGED)

        return dto

    @transaction.atomic
    def request_password_reset(self, data: PasswordResetRequestDTO) -> None:
        """Génère un jeton de réinitialisation de mot de passe (A8 — UC-019)."""
        user = (
            User.objects.filter(is_active=True)
            .filter(Q(email__iexact=data.identifier) | Q(phone=data.identifier))
            .first()
        )
        if user is None:
            return

        org_id = self._resolve_audit_organization_id(user=user)
        if org_id is None:
            return

        raw_token = secrets.token_urlsafe(32)
        token_hash = self._hash_reset_token(raw_token)
        expires_at = timezone.now() + timedelta(minutes=PASSWORD_RESET_TOKEN_TTL_MINUTES)

        PasswordResetToken.objects.filter(user=user, used_at__isnull=True).update(
            used_at=timezone.now()
        )

        reset_token = PasswordResetToken.objects.create(
            user=user,
            token_hash=token_hash,
            expires_at=expires_at,
        )

        event_dto = PasswordResetTokenEventDTO(
            user=UserDTO.from_model(user),
            organization_id=org_id,
            reset_token_id=reset_token.id,
            raw_token=raw_token,
            expires_at=expires_at,
        )
        emit_password_reset_requested(event_dto)

    @transaction.atomic
    def confirm_password_reset(self, data: PasswordResetConfirmDTO) -> UserDTO:
        """Réinitialise le mot de passe via un jeton à usage unique et coupe toutes les sessions (A9)."""
        token_hash = self._hash_reset_token(data.raw_token)
        reset_token = (
            PasswordResetToken.objects.select_related("user")
            .select_for_update()
            .filter(token_hash=token_hash)
            .first()
        )
        if reset_token is None or not reset_token.is_usable:
            raise BusinessValidationError("Le lien de réinitialisation est invalide ou a expiré.")

        user = reset_token.user
        if not user.is_active:
            raise PermissionDeniedError("Ce compte est désactivé.")

        self._validate_user_password(raw_password=data.new_password, user=user)

        now = timezone.now()
        reset_token.used_at = now
        reset_token.save(update_fields=["used_at"])

        user.set_password(data.new_password)
        user.save(update_fields=["password", "updated_at"])

        revoked_count = self._revoke_user_sessions(user.id)
        org_id = self._resolve_audit_organization_id(user=user)

        sec_meta = SecurityMetadataDTO(
            sessions_revoked=revoked_count,
            via_reset_token=True,
            target_organization_id=org_id,
        )
        audit_service.log_security_event(
            event_type=SecurityEvent.EventType.PASSWORD_CHANGED,
            organization_id=org_id,
            user_id=user.id,
            ip_address=data.ip_address or get_current_ip_address(),
            user_agent=data.user_agent or get_current_user_agent(),
            metadata=sec_meta.model_dump(mode="json"),
        )

        dto = UserDTO.from_model(user)
        if org_id is not None:
            emit_user_event(
                dto,
                organization_id=org_id,
                event_type=IAMEventType.PASSWORD_RESET_COMPLETED,
            )

        return dto

    # ==========================================================================
    # 6. Helpers internes
    # ==========================================================================

    @staticmethod
    def _revoke_user_sessions(
        user_id: uuid.UUID,
        *,
        exclude_session_id: Optional[uuid.UUID] = None,
    ) -> int:
        """Compatibilité avec `revoke_sessions_by_user_id` et `revoke_all_user_sessions`."""
        if hasattr(session_lifecycle, "revoke_sessions_by_user_id"):
            return session_lifecycle.revoke_sessions_by_user_id(
                user_id,
                exclude_session_id=exclude_session_id,
            )
        return session_lifecycle.revoke_all_user_sessions(
            User(id=user_id),
            exclude_session_id=exclude_session_id,
        )

    @staticmethod
    def _assert_unique_identifiers(*, email: str | None, phone: str | None) -> None:
        if email and User.objects.filter(email__iexact=email).exists():
            raise ConflictError("Un compte existe déjà avec cette adresse email.")
        if phone and User.objects.filter(phone=phone).exists():
            raise ConflictError("Un compte existe déjà avec ce numéro de téléphone.")

    @staticmethod
    def _validate_user_password(*, raw_password: str, user: User | None = None) -> None:
        try:
            validate_password(raw_password, user=user)
        except DjangoValidationError as exc:
            raise BusinessValidationError(
                "Le mot de passe ne respecte pas les critères de sécurité.",
                details={"reasons": list(exc.messages)},
            ) from exc

    @staticmethod
    def _hash_reset_token(raw_token: str) -> str:
        return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()

    @staticmethod
    def _resolve_audit_organization_id(
        *,
        user: User,
        fallback_org_id: Optional[uuid.UUID] = None,
    ) -> Optional[uuid.UUID]:
        current_org_id = (
            fallback_org_id
            or get_current_organization_id()
            or session_cache.get_user_active_organization_id(user.id)
        )
        if current_org_id is not None:
            return current_org_id

        membership = (
            Membership.objects.filter(user_id=user.id, status=Membership.Status.ACTIVE)
            .order_by("created_at")
            .only("organization_id")
            .first()
        )
        return membership.organization_id if membership else None


user_service = UserService()