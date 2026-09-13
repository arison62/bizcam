"""
apps/core/files/services.py — FileService orchestrates upload, retrieval, and management.

Pipeline (fail-fast, nothing persisted until the last step):
  1. Size validation
  2. MIME detection from content (not client-declared)
  3. Image dimensions extraction (if applicable)
  4. SHA-256 checksum (informational only)
  5. Synchronous antivirus scan (fail‑closed)
  6. Storage write (unique random key)
  7. Metadata persistence

Key design decisions:
- `storage_key` is unique per file (uuid4) — no physical deduplication.
- `checksum` is kept on `File` for integrity/deduplication UI only.
- `delete(hard=True)` is safe because storage keys are never shared.
- `url()` supports `direct`/`signed` (delegates to Django Storage) or `proxy` (local private files).
"""

import os
import uuid
from typing import BinaryIO

from django.contrib.contenttypes.models import ContentType
from django.core.files import File as DjangoFile
from django.db import transaction
from django.http import FileResponse
from django.utils import timezone

from apps.core.files.exceptions import FileRecordNotFoundError, FileValidationError
from apps.core.files.images.services import SUPPORTED_IMAGES, make_rendition, read_dimensions, validate_image
from apps.core.files.models import File, FileAttachment
from apps.core.files.security.antivirus import scan
from apps.core.files.security.mime import detect_mime_type
from apps.core.files.security.validators import compute_sha256, get_size, validate_mime, validate_size
from apps.core.files.storage import get_profile_config, get_storage_for_profile

NAME_MAX_LENGTH = 255


def _safe_name(name: str) -> str:
    """Strip path components and truncate to field length."""
    name = os.path.basename(name).strip()
    name = name[:NAME_MAX_LENGTH]
    return name or "file"


def _extension(name: str) -> str:
    return os.path.splitext(name)[1].lower().lstrip(".")


def _random_storage_key(extension: str) -> str:
    key = f"files/{uuid.uuid4().hex}"
    return f"{key}.{extension}" if extension else key


class FileService:
    def upload(
        self,
        *,
        file_obj: BinaryIO,
        name: str,
        profile: str,
        organization_id: uuid.UUID,
        actor_id: "uuid.UUID | None" = None,
        metadata: dict | None = None,
    ) -> File:
        name = _safe_name(name)
        profile_config = get_profile_config(profile)
        storage = get_storage_for_profile(profile)

        size = get_size(file_obj)
        validate_size(size, profile_config.get("MAX_SIZE"))

        mime_type = detect_mime_type(file_obj, name)
        validate_mime(mime_type, profile_config.get("ALLOWED_MIME_TYPES"))

        width = height = None
        if mime_type.startswith("image/"):
            validate_image(mime_type)
            width, height = read_dimensions(file_obj)

        checksum = compute_sha256(file_obj)
        scan(file_obj)

        key = _random_storage_key(_extension(name))
        file_obj.seek(0)
        storage.save(key, DjangoFile(file_obj, name=name))

        return File.objects.create(
            organization_id=organization_id,
            profile=profile,
            storage_key=key,
            name=name,
            mime_type=mime_type,
            size=size,
            checksum=checksum,
            metadata=metadata or {},
            width=width,
            height=height,
            is_public=profile_config.get("IS_PUBLIC", False),
            created_by_id=actor_id,
        )

    def get(self, file_id: uuid.UUID, organization_id: uuid.UUID) -> File:
        try:
            return File.objects.get(
                id=file_id, organization_id=organization_id, status=File.Status.ACTIVE,
            )
        except File.DoesNotExist as exc:
            raise FileRecordNotFoundError(f"File {file_id} not found.") from exc

    def url(self, file: File) -> str:
        """Generate the access URL according to the profile's URL_MODE."""
        config = get_profile_config(file.profile)
        storage = get_storage_for_profile(file.profile)
        url_mode = config.get("URL_MODE", "direct")

        if url_mode == "proxy":
            return f"/api/files/{file.id}/content/"
        if url_mode not in {"direct", "signed"}:
            raise FileValidationError(f"Unsupported URL_MODE: {url_mode!r}.")
        return storage.url(file.storage_key)

    def delete(self, file: File, *, hard: bool = False) -> None:
        """Soft-delete by default. Hard-delete also removes physical bytes."""
        if hard:
            storage = get_storage_for_profile(file.profile)
            storage.delete(file.storage_key)
            file.delete()
            return
        file.status = File.Status.DELETED
        file.deleted_at = timezone.now()
        file.save(update_fields=["status", "deleted_at"])

    @transaction.atomic
    def attach(
        self,
        *,
        file: File,
        target,
        organization_id: uuid.UUID,
        role: str = "default",
        actor_id: "uuid.UUID | None" = None,
        sort_order: int = 0,
        metadata: dict | None = None,
    ) -> FileAttachment:
        if file.organization_id != organization_id:
            raise FileRecordNotFoundError("This file does not belong to this organization.")

        content_type = ContentType.objects.get_for_model(target, for_concrete_model=False)
        return FileAttachment.objects.create(
            organization_id=organization_id,
            file=file,
            content_type=content_type,
            object_id=target.pk,
            role=role,
            sort_order=sort_order,
            metadata=metadata or {},
            created_by_id=actor_id,
        )

    def detach(self, attachment_id: uuid.UUID, organization_id: uuid.UUID) -> None:
        FileAttachment.objects.filter(id=attachment_id, organization_id=organization_id).delete()

    def for_object(self, *, target, organization_id: uuid.UUID, role: str | None = None) -> list[File]:
        """Return active files attached to the given target, ordered by sort_order/created_at."""
        content_type = ContentType.objects.get_for_model(target, for_concrete_model=False)
        qs = FileAttachment.objects.select_related("file").filter(
            organization_id=organization_id,
            content_type=content_type,
            object_id=target.pk,
            file__status=File.Status.ACTIVE,
        )
        if role is not None:
            qs = qs.filter(role=role)
        return [attachment.file for attachment in qs.order_by("sort_order", "created_at")]

    def rendition_url(self, file: File, spec: str) -> str:
        """Generate and cache an image rendition (fit/fill/width)."""
        if file.mime_type not in SUPPORTED_IMAGES:
            raise FileValidationError("Renditions are only available for supported images.")

        try:
            mode, dimensions = spec.split("-", 1)
            if "x" in dimensions:
                width_s, height_s = dimensions.split("x", 1)
                width, height = int(width_s), int(height_s)
            else:
                width, height = int(dimensions), None
        except ValueError as exc:
            raise FileValidationError(
                "Rendition spec must be like fit-200x200, fill-200x200, or width-800."
            ) from exc

        config = get_profile_config(file.profile)
        storage = get_storage_for_profile(file.profile)

        # Probe extension: actual format determined by make_rendition()
        probe_ext = "jpg" if file.mime_type == "image/jpeg" else "png"
        rendition_key = f"renditions/{file.id}/{spec}.{probe_ext}"

        if not storage.exists(rendition_key):
            with storage.open(file.storage_key, "rb") as source:
                content, ext = make_rendition(source, file.mime_type, mode, width, height)
            rendition_key = f"renditions/{file.id}/{spec}.{ext}"
            storage.save(rendition_key, content)

        if config.get("URL_MODE", "direct") == "proxy":
            return f"/api/files/{file.id}/rendition/{spec}/"
        return storage.url(rendition_key)

    def open_response(self, file: File) -> FileResponse:
        """Return a FileResponse for a file (used with URL_MODE='proxy')."""
        storage = get_storage_for_profile(file.profile)
        stream = storage.open(file.storage_key, "rb")
        response = FileResponse(stream, content_type=file.mime_type)
        response["Content-Length"] = str(file.size)
        safe_name = file.name.replace('"', "").replace("\n", "").replace("\r", "")
        response["Content-Disposition"] = f'inline; filename="{safe_name}"'
        return response


file_service = FileService()