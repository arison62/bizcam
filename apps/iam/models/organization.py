"""Hierarchical organizational unit. Replaces V1 flat Organization/Branch."""

from __future__ import annotations

from django.db import models
from django.db.models import Q

from apps.core.models import BizcamBaseModel
from apps.iam.models.user import User


class Organization(BizcamBaseModel):
    """Root tenant OR sub-organization.

    Invariants enforced by the Service layer (V2 forbids DB triggers):
    - root: `parent_id IS NULL` and `root_id = id`
    - sub-org: `parent_id IS NOT NULL` and `root_id = root(parent)`
    - no cycles
    - changing `parent` is a dedicated operation
    """

    class Kind(models.TextChoices):
        ROOT = "ROOT", "Racine"
        SUBSIDIARY = "SUBSIDIARY", "Filiale"
        AGENCY = "AGENCY", "Agence"
        STORE = "STORE", "Boutique"
        DEPARTMENT = "DEPARTMENT", "Département"
        SERVICE = "SERVICE", "Service"
        OFFICE = "OFFICE", "Bureau"
        SITE = "SITE", "Site"
        WAREHOUSE = "WAREHOUSE", "Entrepôt"
        OTHER = "OTHER", "Autre"

    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        SUSPENDED = "SUSPENDED", "Suspendue"
        ARCHIVED = "ARCHIVED", "Archivée"

    parent = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.RESTRICT,
        related_name="children",
        db_column="parent_id",
    )
    root = models.ForeignKey(
        "self",
        on_delete=models.RESTRICT,
        related_name="tenant_organizations",
        db_column="root_id",
    )
    kind = models.CharField(max_length=50, choices=Kind.choices)
    name = models.CharField(max_length=255)
    code = models.CharField(max_length=100, null=True, blank=True)
    country = models.CharField(max_length=100, null=True, blank=True)
    # V3 has FK to core.currencies; kept as plain CharField for now to avoid
    # a cross-app migration dependency at IAM creation time.
    currency = models.CharField(max_length=3, default="XAF")
    timezone = models.CharField(max_length=50, default="Africa/Douala")
    settings = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=30, choices=Status.choices, default=Status.ACTIVE)
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        db_column="created_by",
    )

    class Meta:
        db_table = "organizations"
        constraints = [
            models.UniqueConstraint(
                fields=["root", "code"],
                condition=Q(code__isnull=False),
                name="uq_organizations_root_code",
            ),
        ]
        indexes = [
            models.Index(fields=["parent"], name="idx_organizations_parent"),
            models.Index(fields=["root"], name="idx_organizations_root"),
            models.Index(fields=["root", "status"], name="idx_organizations_root_status"),
        ]

    def __str__(self) -> str:
        return self.name

    @property
    def is_root(self) -> bool:
        return self.parent_id is None