"""RoleAssignment: the central authorization entity."""

from __future__ import annotations

import uuid

from django.db import models
from django.utils import timezone

from apps.iam.models.membership import Membership
from apps.iam.models.organization import Organization
from apps.iam.models.role import Role
from apps.iam.models.user import User


class RoleAssignment(models.Model):
    """User → Membership → RoleAssignment → Role → Permissions.

    `propagate` is a property of the assignment, not the role.

    Immutable once created: an assignment is revoked then recreated, never
    updated in place. Custom shape (no `updated_at`).
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    membership = models.ForeignKey(
        Membership,
        on_delete=models.CASCADE,
        related_name="role_assignments",
        db_column="membership_id",
    )
    role = models.ForeignKey(
        Role, on_delete=models.PROTECT, related_name="assignments", db_column="role_id"
    )
    organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        related_name="role_assignments",
        db_column="organization_id",
    )
    propagate = models.BooleanField(default=False)
    created_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        db_column="created_by",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "role_assignments"
        indexes = [
            models.Index(fields=["membership", "revoked_at"], name="idx_role_assignments_active"),
            models.Index(fields=["membership", "organization"], name="idx_ra_membership_org"),
            models.Index(fields=["role", "organization"], name="idx_role_assignments_role_org"),
        ]

    def __str__(self) -> str:
        return f"{self.role_id} @ {self.organization_id} (propagate={self.propagate})"

    @property
    def is_active(self) -> bool:
        now = timezone.now()
        return self.revoked_at is None and (self.expires_at is None or self.expires_at > now)