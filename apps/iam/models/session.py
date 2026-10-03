# apps/iam/models/session.py
"""Modèles pour les sessions, périphériques, MFA et jetons de réinitialisation."""

from __future__ import annotations

import logging
import uuid

from django.db import models
from django.utils import timezone

from apps.core.models import BizcamCreatedModel
from apps.iam.models.user import User

logger = logging.getLogger(__name__)


class Device(BizcamCreatedModel):
    """Périphérique logique regroupant des sessions."""

    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="devices", db_column="user_id"
    )
    device_identifier = models.CharField(max_length=255)
    platform = models.CharField(max_length=50, null=True, blank=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "devices"
        app_label = "iam"
        indexes = [models.Index(fields=["user"], name="idx_devices_user")]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "device_identifier"],
                name="uq_devices_user_identifier",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.device_identifier} ({self.platform or '?'})"

    @property
    def is_revoked(self) -> bool:
        return self.revoked_at is not None


class Session(models.Model):
    """Session d'application liée à un jeton de rafraîchissement (JWT)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="sessions", db_column="user_id"
    )
    device = models.ForeignKey(
        Device,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="sessions",
        db_column="device_id",
    )
    token_hash = models.CharField(max_length=255)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_activity_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "sessions"
        app_label = "iam"
        indexes = [models.Index(fields=["user"], name="idx_sessions_user")]

    def __str__(self) -> str:
        return f"session {self.id} — user {self.user_id}"

    @property
    def is_active(self) -> bool:
        return self.revoked_at is None and self.expires_at > timezone.now()


class MFADevice(BizcamCreatedModel):
    """Authentificateur MFA."""

    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="mfa_devices", db_column="user_id"
    )
    secret_encrypted = models.TextField()
    is_active = models.BooleanField(default=False)
    verified_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "mfa_devices"
        app_label = "iam"
        indexes = [models.Index(fields=["user"], name="idx_mfa_devices_user")]

    def __str__(self) -> str:
        return f"MFA device {self.id} — user {self.user_id}"


class PasswordResetToken(models.Model):
    """Jeton à usage unique pour la réinitialisation de mot de passe."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="password_reset_tokens",
        db_column="user_id",
    )
    token_hash = models.CharField(max_length=255, unique=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "password_reset_tokens"
        app_label = "iam"
        indexes = [models.Index(fields=["user"], name="idx_password_reset_tokens_user")]

    def __str__(self) -> str:
        return f"reset token {self.id} — user {self.user_id}"

    @property
    def is_usable(self) -> bool:
        return self.used_at is None and self.expires_at > timezone.now()