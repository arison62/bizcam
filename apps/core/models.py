"""
apps/core/models.py — Abstract base models.
"""

import uuid

from django.db import models


class BizcamBaseModel(models.Model):
    """UUID PK + created_at (indexed) + updated_at."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class BizcamIdModel(models.Model):
    """UUID PK only — for global catalogs without timestamps (e.g. Permission)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    class Meta:
        abstract = True


class BizcamCreatedModel(models.Model):
    """UUID PK + created_at only — for immutable-after-create rows (Device, MFA…)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        abstract = True