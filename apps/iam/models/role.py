"""
Role and its explicit junction to Permission.
"""

from __future__ import annotations

from django.db import models

from apps.core.models import BizcamBaseModel
from apps.iam.models.organization import Organization
from apps.iam.models.permission import Permission
from apps.iam.models.user import User


class Role(BizcamBaseModel):
    """Explicit set of permissions.

    - System role (`organization_id IS NULL`, `is_system=True`): BizCam-defined
      (OWNER, ADMIN, MANAGER, ACCOUNTANT, CASHIER…), shared across tenants.
    - Custom role (`organization_id` = a tenant root): usable only within it.

    `rank` bounds delegation: an actor can never assign a role of higher or
    equal rank than their own on the considered scope.
    """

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
        User, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="+", db_column="created_by",
    )

    permissions = models.ManyToManyField(
        Permission, related_name="roles", through="RolePermission", blank=True
    )

    class Meta:
        db_table = "roles"
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "name"], name="uq_roles_organization_name"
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
    """Explicit junction Role ↔ Permission. Composite PK `(role_id, permission_id)`,
    matching the SQL schema (no surrogate `id`)."""

    pk = models.CompositePrimaryKey("role_id", "permission_id")
    role = models.ForeignKey(Role, on_delete=models.CASCADE, db_column="role_id")
    permission = models.ForeignKey(Permission, on_delete=models.CASCADE, db_column="permission_id")

    class Meta:
        db_table = "role_permissions"

    def __str__(self) -> str:
        return f"{self.role_id} -> {self.permission_id}"