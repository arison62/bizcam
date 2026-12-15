# apps/iam/models/session.py
"""
Modèles pour l'index secondaire des sessions Django (`DjangoSessionMeta`),
les périphériques (`Device`), le MFA (`MFADevice`) et les jetons de réinitialisation (`PasswordResetToken`).
La seule source de vérité d'authentification est `django_session` (`django.contrib.sessions`).
"""

from __future__ import annotations

import logging
import uuid

from django.db import models
from django.utils import timezone

from apps.core.models import BizcamCreatedModel
from apps.iam.models.user import User

logger = logging.getLogger(__name__)


class Device(BizcamCreatedModel):
    """Périphérique logique regroupant des sessions (identifié par `X-Device-Id` UUID)."""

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


class DjangoSessionMeta(models.Model):
    """
    Index secondaire (sidecar) de `django_session`.
    Permet les requêtes par utilisateur/appareil et l'application des quotas de connexion.
    La seule source de vérité d'authentification reste `django_session`.
    """

    session_key = models.CharField(max_length=40, primary_key=True)
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="session_meta",
        db_column="user_id",
    )
    device = models.ForeignKey(
        Device,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="session_meta",
        db_column="device_id",
    )
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.TextField(null=True, blank=True)
    platform = models.CharField(max_length=50, null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    last_activity_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()

    class Meta:
        db_table = "iam_session_meta"
        app_label = "iam"
        indexes = [
            models.Index(fields=["user", "expires_at"], name="idx_meta_user_exp"),
            models.Index(fields=["device", "expires_at"], name="idx_meta_device_exp"),
            models.Index(fields=["expires_at"], name="idx_meta_exp"),
        ]

    def __str__(self) -> str:
        return f"session_meta {self.session_key} — user {self.user_id}"

    @property
    def id(self) -> uuid.UUID:
        """Compatibilité directe avec `SessionDTO.id` / `SessionOut.id` (UUID)."""
        return uuid.UUID(self.session_key)

    @property
    def device_identifier(self) -> str | None:
        return self.device.device_identifier if self.device else None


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