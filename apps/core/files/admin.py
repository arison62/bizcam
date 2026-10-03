# apps/core/files/admin.py
"""
Configuration de l'administration Django pour le domaine des fichiers.
Les entités sont strictement en lecture seule : toute mutation doit passer par FileService.
"""

import logging

from django.contrib import admin

from apps.core.files.models import File, FileAttachment

logger = logging.getLogger(__name__)


@admin.register(File)
class FileAdmin(admin.ModelAdmin):
    list_display = ("name", "mime_type", "profile", "size", "status", "created_at")
    list_filter = ("profile", "mime_type", "status", "is_public")
    search_fields = ("name", "checksum")
    readonly_fields = [f.name for f in File._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(FileAttachment)
class FileAttachmentAdmin(admin.ModelAdmin):
    list_display = ("file", "content_type", "object_id", "role", "sort_order", "created_at")
    list_filter = ("role", "content_type")
    search_fields = ("file__name", "object_id")
    readonly_fields = [f.name for f in FileAttachment._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False