# apps/iam/models/permission.py
"""Modèle définissant les permissions atomiques du système."""

from __future__ import annotations

import logging

from django.db import models

from apps.core.models import BizcamIdModel

logger = logging.getLogger(__name__)


class Permission(BizcamIdModel):
    """Capacité atomique (ex: domain.resource.action). Aucun tenant spécifique."""

    code = models.CharField(max_length=150, unique=True)
    resource = models.CharField(max_length=100)
    action = models.CharField(max_length=50)
    platform_only = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    description = models.TextField(null=True, blank=True)

    class Meta:
        db_table = "permissions"
        app_label = "iam"
        ordering = ["code"]
        indexes = [models.Index(fields=["is_active"], name="idx_permissions_active")]

    def __str__(self) -> str:
        return self.code