# apps/iam/models/membership.py
"""Modèle définissant l'appartenance d'un utilisateur à une organisation racine."""

from __future__ import annotations

import logging

from django.db import models
from django.utils import timezone

from apps.core.models import BizcamBaseModel
from apps.iam.models.organization import Organization
from apps.iam.models.user import User

logger = logging.getLogger(__name__)


class Membership(BizcamBaseModel):
    """Liaison Utilisateur ↔ Tenant."""

    class Status(models.TextChoices):
        INVITED = "INVITED", "Invité"
        ACTIVE = "ACTIVE", "Actif"
        SUSPENDED = "SUSPENDED", "Suspendu"
        REVOKED = "REVOKED", "Révoqué"

    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="memberships",
        db_column="organization_id",
    )
    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="memberships", db_column="user_id"
    )
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.INVITED)
    invited_at = models.DateTimeField(default=timezone.now)
    activated_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "memberships"
        app_label = "iam"
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "user"], name="uq_memberships_org_user"
            ),
        ]
        indexes = [
            models.Index(fields=["user", "organization"], name="idx_memberships_user_org"),
            models.Index(fields=["organization", "status"], name="idx_memberships_org_status"),
        ]

    def __str__(self) -> str:
        return f"{self.user_id} @ {self.organization_id} ({self.status})"

    @property
    def is_active(self) -> bool:
        return self.status == self.Status.ACTIVE