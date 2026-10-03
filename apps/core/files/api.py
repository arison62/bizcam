# apps/core/files/api.py
"""
Routeur API (Django Ninja) pour le domaine des fichiers.
Gère l'upload, la récupération, les déclinaisons (renditions) et la suppression.
"""

import logging
import uuid

from django.http import HttpResponseRedirect
from ninja import File, Form, Router, Schema
from ninja.files import UploadedFile
from ninja.errors import HttpError
from ninja.security import django_auth

from apps.core.context import get_current_organization_id, get_current_user_id
from apps.core.files.exceptions import FileError
from apps.core.files.services import file_service

logger = logging.getLogger(__name__)

router = Router(tags=["files"])


def _raise_http(exc: FileError):
    """Convertit une exception métier en erreur HTTP en utilisant son attribut http_status."""
    raise HttpError(exc.http_status, str(exc))


def _get_org_id() -> uuid.UUID:
    """Récupère l'ID de l'organisation depuis le contexte d'exécution transversal."""
    org_id = get_current_organization_id()
    if not org_id:
        raise HttpError(400, "Contexte d'organisation manquant sur la requête.")
    return org_id


class FileOut(Schema):
    id: uuid.UUID
    name: str
    mime_type: str
    size: int
    url: str


@router.post("/upload", auth=django_auth, response=FileOut)
def upload(
    request, 
    file: File[UploadedFile], 
    profile: str = Form("default")
):
    """Upload un fichier en multipart/form-data."""
    try:
        asset = file_service.upload(
            file_obj=file,
            name=file.name,
            profile=profile,
            organization_id=_get_org_id(),
            actor_id=get_current_user_id(),
        )
        return {
            "id": asset.id,
            "name": asset.name,
            "mime_type": asset.mime_type,
            "size": asset.size,
            "url": file_service.url(asset),
        }
    except FileError as exc:
        _raise_http(exc)


@router.get("/{file_id}/url", auth=django_auth)
def file_url(request, file_id: uuid.UUID):
    try:
        asset = file_service.get(file_id, _get_org_id())
        return {"id": str(asset.id), "url": file_service.url(asset)}
    except FileError as exc:
        _raise_http(exc)


@router.get("/{file_id}/content", auth=django_auth)
def content(request, file_id: uuid.UUID):
    """Redirige vers l'URL de stockage (public), ou sert le flux de données (privé)."""
    try:
        asset = file_service.get(file_id, _get_org_id())
        if asset.is_public:
            return HttpResponseRedirect(file_service.url(asset))
        return file_service.open_response(asset)
    except FileError as exc:
        _raise_http(exc)


@router.get("/{file_id}/rendition/{spec}", auth=django_auth)
def rendition(request, file_id: uuid.UUID, spec: str):
    try:
        asset = file_service.get(file_id, _get_org_id())
        return {"url": file_service.rendition_url(asset, spec)}
    except FileError as exc:
        _raise_http(exc)


@router.delete("/{file_id}", auth=django_auth)
def delete(request, file_id: uuid.UUID, hard: bool = False):
    try:
        asset = file_service.get(file_id, _get_org_id())
        file_service.delete(asset, hard=hard)
        return {"success": True}
    except FileError as exc:
        _raise_http(exc)