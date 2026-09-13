"""Atomic capability. Global catalog, no tenant scoping, no timestamps."""

from __future__ import annotations

from django.db import models

from apps.core.models import BizcamIdModel


class Permission(BizcamIdModel):
    """Atomic capability, `domain.resource.action`. No wildcards.

    - `platform_only=True`: only `User.is_superuser` can exercise it.
    - `is_active=False`: deny-by-default, even if a Role still references it.
    """

    code = models.CharField(max_length=150, unique=True)
    resource = models.CharField(max_length=100)
    action = models.CharField(max_length=50)
    platform_only = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    description = models.TextField(null=True, blank=True)

    class Meta:
        db_table = "permissions"
        ordering = ["code"]
        indexes = [models.Index(fields=["is_active"], name="idx_permissions_active")]

    def __str__(self) -> str:
        return self.code