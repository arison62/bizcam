# apps/core/audit/models.py
"""
Modèles d'audit et de sécurité avec leurs QuerySets personnalisés.
Infrastructure transverse pour la traçabilité des opérations métier et techniques.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta
from typing import Optional

from django.db import models
from django.db.models import Count
from django.utils import timezone

logger = logging.getLogger(__name__)


# =============================================================================
# QuerySets
# =============================================================================

class AuditLogQuerySet(models.QuerySet):
    def for_entity(self, entity: str, entity_id: uuid.UUID, organization_id: Optional[uuid.UUID] = None):
        qs = self.filter(entity=entity, entity_id=entity_id)
        if organization_id:
            qs = qs.filter(organization_id=organization_id)
        return qs.order_by("-created_at")

    def for_user(self, user_id: uuid.UUID, organization_id: Optional[uuid.UUID] = None):
        qs = self.filter(user_id=user_id)
        if organization_id:
            qs = qs.filter(organization_id=organization_id)
        return qs.order_by("-created_at")

    def for_organization(self, organization_id: uuid.UUID, action: Optional[str] = None, since: Optional[datetime] = None, until: Optional[datetime] = None):
        qs = self.filter(organization_id=organization_id)
        if action:
            qs = qs.filter(action=action)
        if since:
            qs = qs.filter(created_at__gte=since)
        if until:
            qs = qs.filter(created_at__lte=until)
        return qs.order_by("-created_at")

    def count_by_action(self, organization_id: uuid.UUID, since: Optional[datetime] = None) -> dict[str, int]:
        qs = self.filter(organization_id=organization_id)
        if since:
            qs = qs.filter(created_at__gte=since)
        return dict(qs.values_list("action").annotate(n=Count("id")).values_list("action", "n"))


class SecurityEventQuerySet(models.QuerySet):
    def recent_for_user(self, user_id: uuid.UUID, limit: int = 50):
        return self.filter(user_id=user_id).order_by("-created_at")[:limit]

    def recent_for_organization(self, organization_id: uuid.UUID, limit: int = 100):
        return self.filter(organization_id=organization_id).order_by("-created_at")[:limit]

    def failed_logins(
        self, 
        *, 
        ip_address: Optional[str] = None, 
        user_id: Optional[uuid.UUID] = None, 
        window_minutes: int = 15
    ) -> int:
        """Compte les échecs de connexion récents (utile pour la détection brute-force)."""
        since = timezone.now() - timedelta(minutes=window_minutes)
        qs = self.filter(event_type=SecurityEvent.EventType.LOGIN_FAILED, created_at__gte=since)
        if ip_address:
            qs = qs.filter(ip_address=ip_address)
        if user_id:
            qs = qs.filter(user_id=user_id)
        return qs.count()

    def count_by_type(self, organization_id: Optional[uuid.UUID] = None, since: Optional[datetime] = None) -> dict[str, int]:
        qs = self.all()
        if organization_id:
            qs = qs.filter(organization_id=organization_id)
        if since:
            qs = qs.filter(created_at__gte=since)
        return dict(qs.values_list("event_type").annotate(n=Count("id")).values_list("event_type", "n"))


# =============================================================================
# Models
# =============================================================================

class AuditLog(models.Model):
    """Trace d'une opération métier ou administrative."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization_id = models.UUIDField(db_index=True)
    user_id = models.UUIDField(null=True, blank=True)
    action = models.CharField(max_length=50)
    entity = models.CharField(max_length=100, null=True, blank=True)
    entity_id = models.UUIDField(null=True, blank=True)
    payload_before = models.JSONField(null=True, blank=True)
    payload_after = models.JSONField(null=True, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = AuditLogQuerySet.as_manager()

    class Meta:
        db_table = "audit_logs"
        app_label = "core"
        indexes = [
            models.Index(fields=["organization_id", "entity", "entity_id"], name="idx_audit_logs_org_entity"),
            models.Index(fields=["-created_at"], name="idx_audit_logs_created_at"),
            models.Index(fields=["user_id", "-created_at"], name="idx_audit_logs_user_created"),
        ]

    def __str__(self) -> str:
        return f"{self.action} — {self.entity}:{self.entity_id}"


class SecurityEvent(models.Model):
    """Trace d'un événement de sécurité ou d'authentification."""

    class EventType(models.TextChoices):
        LOGIN_SUCCESS = "LOGIN_SUCCESS", "Connexion réussie"
        LOGIN_FAILED = "LOGIN_FAILED", "Connexion échouée"
        MFA_ENABLED = "MFA_ENABLED", "MFA activé"
        MFA_FAILED = "MFA_FAILED", "Échec MFA"
        PASSWORD_CHANGED = "PASSWORD_CHANGED", "Mot de passe modifié"
        SESSION_REVOKED = "SESSION_REVOKED", "Session révoquée"
        PERMISSION_DENIED = "PERMISSION_DENIED", "Permission refusée"
        ACCOUNT_LOCKED = "ACCOUNT_LOCKED", "Compte verrouillé"
        OUTBOX_MESSAGE_DEAD = "OUTBOX_MESSAGE_DEAD", "Message outbox mort"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization_id = models.UUIDField(null=True, blank=True, db_index=True)
    user_id = models.UUIDField(null=True, blank=True)
    event_type = models.CharField(max_length=50, choices=EventType.choices)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.TextField(null=True, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = SecurityEventQuerySet.as_manager()

    class Meta:
        db_table = "security_events"
        app_label = "core"
        indexes = [
            models.Index(fields=["organization_id", "-created_at"], name="idx_security_events_org"),
            models.Index(fields=["event_type", "-created_at"], name="idx_security_events_type_created"),
            models.Index(fields=["user_id", "-created_at"], name="idx_security_events_user_created"),
        ]

    def __str__(self) -> str:
        return f"{self.event_type} — {self.created_at:%Y-%m-%d %H:%M}"