# apps/iam/models/role.py
"""Modèle de rôle et de sa liaison aux permissions."""

from __future__ import annotations

import logging

from django.db import models
from django.db.models import Q

from apps.core.models import BizcamBaseModel
from apps.iam.models.organization import Organization
from apps.iam.models.permission import Permission
from apps.iam.models.user import User

logger = logging.getLogger(__name__)


class Role(BizcamBaseModel):
    """Ensemble explicite de permissions (Système ou Custom par tenant)."""

    organization = models.ForeignKey(
        Organization,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="roles",
        db_column="organization_id",
    )
    name = models.CharField(max_length=100)
    description = models.TextField(null=True, blank=True)
    rank = models.IntegerField(default=0)
    is_system = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        db_column="created_by",
    )
    permissions = models.ManyToManyField(
        Permission, related_name="roles", through="RolePermission", blank=True
    )

    class Meta:
        db_table = "roles"
        app_label = "iam"
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "name"],
                name="uq_roles_organization_name",
            ),
            models.UniqueConstraint(
                fields=["name"],
                condition=Q(organization__isnull=True),
                name="uq_roles_global_name",
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "is_active"], name="idx_roles_org_active"),
            models.Index(fields=["rank"], name="idx_roles_rank"),
        ]

    def __str__(self) -> str:
        return self.name

    @property
    def is_global(self) -> bool:
        return self.organization_id is None


class RolePermission(models.Model):
    """Table de jonction stricte entre Role et Permission avec clé primaire composite."""

    pk = models.CompositePrimaryKey("role_id", "permission_id")
    role = models.ForeignKey(Role, on_delete=models.CASCADE, db_column="role_id")
    permission = models.ForeignKey(Permission, on_delete=models.CASCADE, db_column="permission_id")

    class Meta:
        db_table = "role_permissions"
        app_label = "iam"

    def __str__(self) -> str:
        return f"{self.role_id} -> {self.permission_id}"