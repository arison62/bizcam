# apps/iam/events.py
"""
Module d'événements métier du domaine IAM.
Encapsule l'écriture dans la Transactional Outbox (`apps.core.events.outbox`) et
la déduplication des consommateurs via `ProcessedMessage` (`apps.core.events.models`).
Réutilise directement les DTOs canoniques de `apps.iam.dto.*`.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime
from enum import StrEnum
from typing import Callable

from django.db import transaction

from apps.core.context import get_current_correlation_id
from apps.core.dtos import BaseDTO
from apps.core.events.models import OutboxMessage, ProcessedMessage
from apps.core.events.outbox import write_event
from apps.iam.dto.membership import MembershipDTO
from apps.iam.dto.organization import OrganizationDTO
from apps.iam.dto.role import RoleAssignmentDTO, RoleDTO
from apps.iam.dto.user import EmployeeResultDTO, RegisterResultDTO, UserDTO

logger = logging.getLogger("app.iam.events")


class IAMEventType(StrEnum):
    """Catalogue des événements métier émis par l'application `iam`."""

    # Utilisateurs & Authentification
    USER_REGISTERED = "iam.user.registered"
    EMPLOYEE_PROVISIONED = "iam.employee.provisioned"
    USER_ACTIVATED = "iam.user.activated"
    USER_UPDATED = "iam.user.updated"
    USER_DEACTIVATED = "iam.user.deactivated"
    PASSWORD_CHANGED = "iam.user.password_changed"
    PASSWORD_RESET_REQUESTED = "iam.user.password_reset_requested"
    PASSWORD_RESET_COMPLETED = "iam.user.password_reset_completed"

    # Organisations
    ORGANIZATION_CREATED = "iam.organization.created"
    ORGANIZATION_UPDATED = "iam.organization.updated"
    ORGANIZATION_DEACTIVATED = "iam.organization.deactivated"
    ORGANIZATION_REACTIVATED = "iam.organization.reactivated"

    # Memberships
    MEMBER_INVITED = "iam.member.invited"
    MEMBER_ACTIVATED = "iam.member.activated"
    MEMBER_REVOKED = "iam.member.revoked"

    # Rôles & Affectations
    ROLE_CREATED = "iam.role.created"
    ROLE_UPDATED = "iam.role.updated"
    ROLE_DEACTIVATED = "iam.role.deactivated"
    ROLE_ASSIGNED = "iam.role.assigned"
    ROLE_REVOKED = "iam.role.revoked"


class PasswordResetTokenEventDTO(BaseDTO):
    """
    Seul DTO spécifique aux événements : utilisé par `request_password_reset`
    car le service ne retourne rien à l'appelant HTTP (protection anti-énumération),
    mais le worker de notification a besoin des métadonnées du jeton.
    """

    user: UserDTO
    organization_id: uuid.UUID
    reset_token_id: uuid.UUID
    raw_token: str
    expires_at: datetime


# ==============================================================================
# Émetteurs d'Événements (Producteurs Outbox)
# ==============================================================================

def emit_iam_event(
    *,
    organization_id: uuid.UUID,
    aggregate_type: str,
    aggregate_id: uuid.UUID,
    event_type: IAMEventType,
    dto: BaseDTO,
    criticality: str = OutboxMessage.Criticality.STANDARD,
    dispatch_hint: str = OutboxMessage.DispatchHint.IMMEDIATE,
) -> OutboxMessage:
    """
    Écrit un événement IAM dans `outbox_messages` au sein de la transaction courante.
    La sérialisation `.model_dump(mode="json")` est confinée ici.
    """
    return write_event(
        organization_id=organization_id,
        aggregate_type=aggregate_type,
        aggregate_id=aggregate_id,
        event_type=str(event_type),
        payload=dto.model_dump(mode="json"),
        correlation_id=get_current_correlation_id(),
        criticality=criticality,
        dispatch_hint=dispatch_hint,
    )


def emit_user_registered(result: RegisterResultDTO) -> OutboxMessage:
    return emit_iam_event(
        organization_id=result.organization.id,
        aggregate_type="User",
        aggregate_id=result.user.id,
        event_type=IAMEventType.USER_REGISTERED,
        dto=result,
        criticality=OutboxMessage.Criticality.CRITICAL,
    )


def emit_employee_provisioned(
    result: EmployeeResultDTO,
    *,
    root_organization_id: uuid.UUID,
) -> OutboxMessage:
    return emit_iam_event(
        organization_id=root_organization_id,
        aggregate_type="User",
        aggregate_id=result.user.id,
        event_type=IAMEventType.EMPLOYEE_PROVISIONED,
        dto=result,
        criticality=OutboxMessage.Criticality.CRITICAL,
    )


def emit_user_event(
    user_dto: UserDTO,
    *,
    organization_id: uuid.UUID,
    event_type: IAMEventType,
    criticality: str = OutboxMessage.Criticality.STANDARD,
) -> OutboxMessage:
    return emit_iam_event(
        organization_id=organization_id,
        aggregate_type="User",
        aggregate_id=user_dto.id,
        event_type=event_type,
        dto=user_dto,
        criticality=criticality,
    )


def emit_password_reset_requested(dto: PasswordResetTokenEventDTO) -> OutboxMessage:
    return emit_iam_event(
        organization_id=dto.organization_id,
        aggregate_type="User",
        aggregate_id=dto.user.id,
        event_type=IAMEventType.PASSWORD_RESET_REQUESTED,
        dto=dto,
        criticality=OutboxMessage.Criticality.CRITICAL,
    )


def emit_organization_event(
    org_dto: OrganizationDTO,
    *,
    event_type: IAMEventType,
) -> OutboxMessage:
    return emit_iam_event(
        organization_id=org_dto.root_id,
        aggregate_type="Organization",
        aggregate_id=org_dto.id,
        event_type=event_type,
        dto=org_dto,
    )


def emit_membership_event(
    membership_dto: MembershipDTO,
    *,
    event_type: IAMEventType,
) -> OutboxMessage:
    return emit_iam_event(
        organization_id=membership_dto.organization_id,
        aggregate_type="Membership",
        aggregate_id=membership_dto.id,
        event_type=event_type,
        dto=membership_dto,
    )


def emit_role_event(
    role_dto: RoleDTO,
    *,
    organization_id: uuid.UUID,
    event_type: IAMEventType,
) -> OutboxMessage:
    return emit_iam_event(
        organization_id=organization_id,
        aggregate_type="Role",
        aggregate_id=role_dto.id,
        event_type=event_type,
        dto=role_dto,
    )


def emit_role_assignment_event(
    assignment_dto: RoleAssignmentDTO,
    *,
    root_organization_id: uuid.UUID,
    event_type: IAMEventType,
) -> OutboxMessage:
    return emit_iam_event(
        organization_id=root_organization_id,
        aggregate_type="RoleAssignment",
        aggregate_id=assignment_dto.id,
        event_type=event_type,
        dto=assignment_dto,
    )


# ==============================================================================
# Consommateur Idempotent d'Événements Outbox (UC-024)
# ==============================================================================

def run_idempotent_handler(
    *,
    message: OutboxMessage,
    handler_name: str,
    callback: Callable[[OutboxMessage], None],
) -> bool:
    """
    Exécute un handler d'événement Outbox de manière idempotente grâce à `ProcessedMessage`.
    Retourne `True` si le handler a été exécuté, `False` s'il avait déjà été traité avec succès.
    """
    already_processed = ProcessedMessage.objects.filter(
        message=message,
        handler_name=handler_name,
        status=ProcessedMessage.Status.SUCCESS,
    ).exists()
    if already_processed:
        logger.debug("Message %s déjà traité par %s — ignoré.", message.id, handler_name)
        return False

    try:
        with transaction.atomic():
            callback(message)
            ProcessedMessage.objects.update_or_create(
                message=message,
                handler_name=handler_name,
                defaults={
                    "status": ProcessedMessage.Status.SUCCESS,
                    "last_error": None,
                },
            )
        return True
    except Exception as exc:
        ProcessedMessage.objects.update_or_create(
            message=message,
            handler_name=handler_name,
            defaults={
                "status": ProcessedMessage.Status.FAILED,
                "last_error": str(exc),
            },
        )
        raise