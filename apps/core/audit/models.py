"""
apps/core/audit/models.py — AuditLog and SecurityEvent.

Both live in `apps.core`: they are transversal infrastructure consumable by
any domain (a cancelled sale, a stock adjustment are also AuditLog entries).
`organization_id` and `user_id` are plain UUIDs (no FK to iam.Organization/User):
`apps.core` must never import a business model at load time.

Written synchronously by the calling Services via repositories, never through
the EventBus — an audit log must not fail silently because no handler exists.
"""

from __future__ import annotations

import uuid

from django.db import models


class AuditLog(models.Model):
    """Business/administrative operation trace. Always attached to an
    organization (a fact of audit always describes a tenant event)."""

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

    class Meta:
        db_table = "audit_logs"
        indexes = [
            models.Index(fields=["organization_id", "entity", "entity_id"], name="idx_audit_logs_org_entity"),
            models.Index(fields=["-created_at"], name="idx_audit_logs_created_at"),
            models.Index(fields=["user_id", "-created_at"], name="idx_audit_logs_user_created"),
        ]

    def __str__(self) -> str:
        return f"{self.action} — {self.entity}:{self.entity_id}"


class SecurityEvent(models.Model):
    """Security/authentication audit. `organization_id` is nullable by design:
    pre-authentication events are not tied to a tenant."""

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

    class Meta:
        db_table = "security_events"
        indexes = [
            models.Index(fields=["organization_id", "-created_at"], name="idx_security_events_org"),
            models.Index(fields=["event_type", "-created_at"], name="idx_security_events_type_created"),
            models.Index(fields=["user_id", "-created_at"], name="idx_security_events_user_created"),
        ]

    def __str__(self) -> str:
        return f"{self.event_type} — {self.created_at:%Y-%m-%d %H:%M}"