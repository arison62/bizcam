"""
apps/core/files/security/validators.py — File validation utilities.

Provides:
- get_size(): retrieve file size with a safety check for empty files.
- compute_sha256(): calculate SHA-256 checksum.
- validate_size(): ensure file size does not exceed the allowed maximum.
- validate_mime(): ensure MIME type is in the allowed list.
"""

import hashlib
from typing import BinaryIO

from apps.core.files.exceptions import FileTooLargeError, FileValidationError, UnsupportedMimeTypeError

CHUNK_SIZE = 1024 * 1024


def get_size(file_obj: BinaryIO) -> int:
    """Return the file size in bytes. Raises FileValidationError if empty."""
    current = file_obj.tell()
    file_obj.seek(0, 2)
    size = file_obj.tell()
    file_obj.seek(current)
    if size <= 0:
        raise FileValidationError("Fichier vide, non autorisé.")
    return size


def compute_sha256(file_obj: BinaryIO) -> str:
    """Compute the SHA-256 hash of the file content."""
    file_obj.seek(0)
    digest = hashlib.sha256()
    for chunk in iter(lambda: file_obj.read(CHUNK_SIZE), b""):
        digest.update(chunk)
    file_obj.seek(0)
    return digest.hexdigest()


def validate_size(size: int, maximum: int | None) -> None:
    """Raise FileTooLargeError if size exceeds maximum (if set)."""
    if maximum is not None and size > maximum:
        raise FileTooLargeError(f"Taille {size} octets, limite autorisée : {maximum} octets.")


def validate_mime(mime_type: str, allowed: set[str] | frozenset[str] | None) -> None:
    """Raise UnsupportedMimeTypeError if mime_type is not in allowed set."""
    if allowed and mime_type not in allowed:
        raise UnsupportedMimeTypeError(f"Type MIME non autorisé : {mime_type}")