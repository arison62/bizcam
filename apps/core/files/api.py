"""
apps/core/files/api.py — Django Ninja router for file endpoints.

Handles upload, download, rendition, and deletion.
- All endpoints use `django_auth`.
- Exceptions from `apps.core.files.exceptions` are converted to `HttpError`
  with appropriate status codes (see `_STATUS_BY_EXCEPTION`).
- Public file content redirects to the storage URL; private content is streamed
  through the server (for local filesystem backends with `URL_MODE="proxy"`).

Integration:
    from apps.core.files.api import router as files_router
    api.add_router("/files/", files_router)
"""

import uuid

from django.http import HttpResponseRedirect
from ninja import File as NinjaFile, Router, Schema, UploadedFile
from ninja.errors import HttpError
from ninja.security import django_auth

from apps.core.files.exceptions import (
    AntivirusUnavailableError,
    FileError,
    FileProfileNotFoundError,
    FileRecordNotFoundError,
    FileStorageNotFoundError,
    FileTooLargeError,
    FileValidationError,
    UnsupportedMimeTypeError,
    VirusDetectedError,
)
from apps.core.files.facade import files

router = Router(tags=["files"])

_STATUS_BY_EXCEPTION = {
    FileRecordNotFoundError: 404,
    FileProfileNotFoundError: 400,
    FileStorageNotFoundError: 500,
    FileTooLargeError: 413,
    UnsupportedMimeTypeError: 415,
    FileValidationError: 400,
    VirusDetectedError: 422,
    AntivirusUnavailableError: 503,
}


def _raise_http(exc: FileError):
    status = _STATUS_BY_EXCEPTION.get(type(exc), 400)
    raise HttpError(status, str(exc))


def _organization_id(request) -> uuid.UUID:
    org_id = getattr(request, "organization_id", None)
    if not org_id:
        raise HttpError(400, "Organization context missing on request.")
    return org_id


class FileOut(Schema):
    id: uuid.UUID
    name: str
    mime_type: str
    size: int
    url: str


@router.post("/upload", auth=django_auth, response=FileOut)
def upload(request, file: UploadedFile = NinjaFile(...), profile: str = "default"):
    try:
        asset = files.upload(
            file_obj=file.file,
            name=file.name,
            profile=profile,
            organization_id=_organization_id(request),
            actor_id=getattr(request.user, "id", None),
        )
        return {
            "id": asset.id,
            "name": asset.name,
            "mime_type": asset.mime_type,
            "size": asset.size,
            "url": files.url(asset),
        }
    except FileError as exc:
        _raise_http(exc)


@router.get("/{file_id}/url", auth=django_auth)
def file_url(request, file_id: uuid.UUID):
    try:
        asset = files.get(file_id, _organization_id(request))
        return {"id": str(asset.id), "url": files.url(asset)}
    except FileError as exc:
        _raise_http(exc)


@router.get("/{file_id}/content", auth=django_auth)
def content(request, file_id: uuid.UUID):
    """Public files redirect to the storage URL; private ones are streamed."""
    try:
        asset = files.get(file_id, _organization_id(request))
        if asset.is_public:
            return HttpResponseRedirect(files.url(asset))
        return files.open_response(asset)
    except FileError as exc:
        _raise_http(exc)


@router.get("/{file_id}/rendition/{spec}", auth=django_auth)
def rendition(request, file_id: uuid.UUID, spec: str):
    try:
        asset = files.get(file_id, _organization_id(request))
        return {"url": files.rendition_url(asset, spec)}
    except FileError as exc:
        _raise_http(exc)


@router.delete("/{file_id}", auth=django_auth)
def delete(request, file_id: uuid.UUID, hard: bool = False):
    try:
        asset = files.get(file_id, _organization_id(request))
        files.delete(asset, hard=hard)
        return {"success": True}
    except FileError as exc:
        _raise_http(exc)