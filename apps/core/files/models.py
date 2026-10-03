# apps/core/files/models.py
"""
Modèles du domaine des fichiers.
Gère les métadonnées physiques (File) et l'attachement polymorphique aux entités métier (FileAttachment).
"""

import logging
import uuid

from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import models

logger = logging.getLogger(__name__)


class File(models.Model):
    """Métadonnées d'un fichier physique et référence de stockage."""

    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Actif"
        DELETED = "DELETED", "Supprimé"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization_id = models.UUIDField(db_index=True)
    profile = models.CharField(max_length=100, db_index=True)
    storage_key = models.CharField(max_length=500, unique=True)
    
    name = models.CharField(max_length=255)
    mime_type = models.CharField(max_length=255)
    size = models.BigIntegerField()
    checksum = models.CharField(max_length=64, db_index=True)
    
    metadata = models.JSONField(default=dict, blank=True)
    is_public = models.BooleanField(default=False)
    
    width = models.PositiveIntegerField(null=True, blank=True)
    height = models.PositiveIntegerField(null=True, blank=True)
    
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.ACTIVE, db_index=True,
    )
    
    created_by_id = models.UUIDField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "files"
        app_label = "core"
        indexes = [
            models.Index(fields=["organization_id", "profile"], name="files_org_prf_idx"),
            models.Index(fields=["organization_id", "status"], name="files_org_sts_idx"),
            models.Index(fields=["organization_id", "checksum"], name="files_org_chk_idx"),
        ]

    def __str__(self) -> str:
        return self.name


class FileAttachment(models.Model):
    """Liaison polymorphique entre un fichier et un modèle métier (via ContentType)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization_id = models.UUIDField(db_index=True)

    file = models.ForeignKey(File, on_delete=models.CASCADE, related_name="attachments")

    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.UUIDField(db_index=True)
    target = GenericForeignKey("content_type", "object_id")

    role = models.CharField(max_length=100, default="default")
    sort_order = models.PositiveIntegerField(default=0)
    metadata = models.JSONField(default=dict, blank=True)

    created_by_id = models.UUIDField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "file_attachments"
        app_label = "core"
        indexes = [
            models.Index(fields=["organization_id", "content_type", "object_id"], name="fileatt_org_ct_obj_idx"),
            models.Index(fields=["file", "role"], name="fileatt_file_role_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.file_id} -> {self.content_type_id}:{self.object_id} ({self.role})"