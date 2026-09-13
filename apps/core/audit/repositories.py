"""
apps/core/audit/repositories.py — Repositories for AuditLog and SecurityEvent.

Both extend `BaseRepository` for standard access (`get_by_id`, `paginate`,
`list_all`) but override `update` / `delete` to protect immutability.

Write path is `log()` (explicit intent), not `create()`. `create()` is also
overridden to raise, forcing callers through `log()`.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any, Optional

from django.db.models import Count, QuerySet
from django.utils import timezone

from apps.core.audit.models import AuditLog, SecurityEvent
from apps.core.repositories.base import BaseRepository


class _ImmutableRepositoryMixin:
    """Audit records are append-only. Any mutation attempt raises loudly."""

    def create(self, **fields):
        raise NotImplementedError(
            f"{type(self).__name__}.create() is disabled: use log() instead."
        )

    def update(self, instance, **fields):
        raise NotImplementedError(
            f"{type(self).__name__}.update() is disabled: audit records are immutable."
        )

    def delete(self, instance):
        raise NotImplementedError(
            f"{type(self).__name__}.delete() is disabled: audit records are immutable."
        )


# =============================================================================
# AuditLogRepository
# =============================================================================

class AuditLogRepository(_ImmutableRepositoryMixin, BaseRepository[AuditLog]):
    """Business/administrative audit trail."""

    def _get_base_queryset(self) -> QuerySet[AuditLog]:
        return AuditLog.objects.all()

    # -------------------------------------------------------------------------
    # Write
    # -------------------------------------------------------------------------

    def log(
        self,
        action: str,
        *,
        organization_id: uuid.UUID,
        user_id: Optional[uuid.UUID] = None,
        entity: Optional[str] = None,
        entity_id: Optional[uuid.UUID] = None,
        payload_before: Optional[dict[str, Any]] = None,
        payload_after: Optional[dict[str, Any]] = None,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
    ) -> AuditLog:
        return AuditLog.objects.create(
            action=action,
            organization_id=organization_id,
            user_id=user_id,
            entity=entity,
            entity_id=entity_id,
            payload_before=payload_before,
            payload_after=payload_after,
            ip_address=ip_address,
            user_agent=user_agent,
        )

    # -------------------------------------------------------------------------
    # Read
    # -------------------------------------------------------------------------

    def for_entity(
        self,
        entity: str,
        entity_id: uuid.UUID,
        *,
        organization_id: Optional[uuid.UUID] = None,
    ) -> QuerySet[AuditLog]:
        """All audit events for a specific entity, newest first."""
        qs = self._get_base_queryset().filter(entity=entity, entity_id=entity_id)
        if organization_id is not None:
            qs = qs.filter(organization_id=organization_id)
        return qs.order_by("-created_at")

    def for_user(
        self,
        user_id: uuid.UUID,
        *,
        organization_id: Optional[uuid.UUID] = None,
        limit: int = 100,
    ) -> QuerySet[AuditLog]:
        qs = self._get_base_queryset().filter(user_id=user_id)
        if organization_id is not None:
            qs = qs.filter(organization_id=organization_id)
        return qs.order_by("-created_at")[:limit]

    def for_organization(
        self,
        organization_id: uuid.UUID,
        *,
        action: Optional[str] = None,
        since: Optional[datetime] = None,
        until: Optional[datetime] = None,
    ) -> QuerySet[AuditLog]:
        qs = self._get_base_queryset().filter(organization_id=organization_id)
        if action is not None:
            qs = qs.filter(action=action)
        if since is not None:
            qs = qs.filter(created_at__gte=since)
        if until is not None:
            qs = qs.filter(created_at__lte=until)
        return qs.order_by("-created_at")

    def count_by_action(
        self,
        organization_id: uuid.UUID,
        *,
        since: Optional[datetime] = None,
    ) -> dict[str, int]:
        """Aggregate counts per action for dashboards/metrics."""
        qs = self._get_base_queryset().filter(organization_id=organization_id)
        if since is not None:
            qs = qs.filter(created_at__gte=since)
        return dict(qs.values_list("action").annotate(n=Count("id")).values_list("action", "n"))


# =============================================================================
# SecurityEventRepository
# =============================================================================

class SecurityEventRepository(_ImmutableRepositoryMixin, BaseRepository[SecurityEvent]):
    """Security/authentication audit trail."""

    def _get_base_queryset(self) -> QuerySet[SecurityEvent]:
        return SecurityEvent.objects.all()

    # -------------------------------------------------------------------------
    # Write
    # -------------------------------------------------------------------------

    def log(
        self,
        event_type: str,
        *,
        organization_id: Optional[uuid.UUID] = None,
        user_id: Optional[uuid.UUID] = None,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
        metadata: Optional[dict] = None,
    ) -> SecurityEvent:
        return SecurityEvent.objects.create(
            event_type=event_type,
            organization_id=organization_id,
            user_id=user_id,
            ip_address=ip_address,
            user_agent=user_agent,
            metadata=metadata or {},
        )

    # -------------------------------------------------------------------------
    # Read
    # -------------------------------------------------------------------------

    def recent_for_user(
        self,
        user_id: uuid.UUID,
        *,
        limit: int = 50,
    ) -> QuerySet[SecurityEvent]:
        return self._get_base_queryset().filter(user_id=user_id).order_by("-created_at")[:limit]

    def recent_for_organization(
        self,
        organization_id: uuid.UUID,
        *,
        limit: int = 100,
    ) -> QuerySet[SecurityEvent]:
        return (
            self._get_base_queryset()
            .filter(organization_id=organization_id)
            .order_by("-created_at")[:limit]
        )

    def failed_logins(
        self,
        *,
        ip_address: Optional[str] = None,
        user_id: Optional[uuid.UUID] = None,
        window_minutes: int = 15,
    ) -> int:
        """Count recent LOGIN_FAILED events. Used for brute-force detection."""
        since = timezone.now() - timedelta(minutes=window_minutes)
        qs = self._get_base_queryset().filter(
            event_type=SecurityEvent.EventType.LOGIN_FAILED,
            created_at__gte=since,
        )
        if ip_address is not None:
            qs = qs.filter(ip_address=ip_address)
        if user_id is not None:
            qs = qs.filter(user_id=user_id)
        return qs.count()

    def count_by_type(
        self,
        *,
        organization_id: Optional[uuid.UUID] = None,
        since: Optional[datetime] = None,
    ) -> dict[str, int]:
        qs = self._get_base_queryset()
        if organization_id is not None:
            qs = qs.filter(organization_id=organization_id)
        if since is not None:
            qs = qs.filter(created_at__gte=since)
        return dict(qs.values_list("event_type").annotate(n=Count("id")).values_list("event_type", "n"))