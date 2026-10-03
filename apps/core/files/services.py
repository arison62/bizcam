# apps/core/files/services.py
"""
Service d'orchestration du domaine des fichiers.
Gère l'upload (validation stricte, antivirus, stockage), la récupération, 
les rendus d'images et le cycle de vie physique et logique.
"""

import logging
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

logger = logging.getLogger(__name__)

NAME_MAX_LENGTH = 255


def _safe_name(name: str) -> str:
    """Nettoie le nom de fichier et le tronque à la taille maximale du champ."""
    name = os.path.basename(name).strip()
    name = name[:NAME_MAX_LENGTH]
    return name or "file"


def _extension(name: str) -> str:
    return os.path.splitext(name)[1].lower().lstrip(".")


def _random_storage_key(extension: str) -> str:
    """Génère une clé de stockage globalement unique (UUID4)."""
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
        actor_id: uuid.UUID | None = None,
        metadata: dict | None = None,
    ) -> File:
        """
        Exécute le pipeline d'upload complet et sécurisé.
        Aucune donnée n'est persistée si l'une des étapes de validation échoue.
        """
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
            raise FileRecordNotFoundError(f"Fichier {file_id} introuvable.") from exc

    def url(self, file: File) -> str:
        """Génère l'URL d'accès selon le mode configuré par le profil (direct, signed, proxy)."""
        config = get_profile_config(file.profile)
        storage = get_storage_for_profile(file.profile)
        url_mode = config.get("URL_MODE", "direct")

        if url_mode == "proxy":
            return f"/api/files/{file.id}/content/"
        if url_mode not in {"direct", "signed"}:
            raise FileValidationError(f"URL_MODE non supporté : {url_mode!r}.")
        return storage.url(file.storage_key)

    def delete(self, file: File, *, hard: bool = False) -> None:
        """
        Supprime un fichier (logique par défaut).
        Une suppression 'hard' détruit également l'objet physique sur le stockage.
        """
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
        actor_id: uuid.UUID | None = None,
        sort_order: int = 0,
        metadata: dict | None = None,
    ) -> FileAttachment:
        """Attache un fichier existant à une entité métier (polymorphique)."""
        if file.organization_id != organization_id:
            raise FileRecordNotFoundError("Ce fichier n'appartient pas à cette organisation.")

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
        """Retourne la liste ordonnée des fichiers actifs rattachés à une cible."""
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
        """Génère (et met en cache) une déclinaison d'image selon une spécification (ex: fit-200x200)."""
        if file.mime_type not in SUPPORTED_IMAGES:
            raise FileValidationError("Les déclinaisons ne sont disponibles que pour les images supportées.")

        try:
            mode, dimensions = spec.split("-", 1)
            if "x" in dimensions:
                width_s, height_s = dimensions.split("x", 1)
                width, height = int(width_s), int(height_s)
            else:
                width, height = int(dimensions), None
        except ValueError as exc:
            raise FileValidationError(
                "Le format de la spécification doit être de type fit-200x200, fill-200x200, ou width-800."
            ) from exc

        config = get_profile_config(file.profile)
        storage = get_storage_for_profile(file.profile)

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
        """Génère une FileResponse Django pour servir le fichier (mode proxy)."""
        storage = get_storage_for_profile(file.profile)
        stream = storage.open(file.storage_key, "rb")
        response = FileResponse(stream, content_type=file.mime_type)
        response["Content-Length"] = str(file.size)
        safe_name = file.name.replace('"', "").replace("\n", "").replace("\r", "")
        response["Content-Disposition"] = f'inline; filename="{safe_name}"'
        return response


file_service = FileService()