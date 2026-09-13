"""
apps/core/files/__init__.py — Public interface for the file domain.
"""

from .facade import files
from .models import File, FileAttachment
from .exceptions import (
    FileError,
    FileProfileNotFoundError,
    FileStorageNotFoundError,
    FileTooLargeError,
    UnsupportedMimeTypeError,
    FileValidationError,
    FileRecordNotFoundError,
    VirusDetectedError,
    AntivirusUnavailableError,
)

__all__ = [
    "files",
    "File",
    "FileAttachment",
    "FileError",
    "FileProfileNotFoundError",
    "FileStorageNotFoundError",
    "FileTooLargeError",
    "UnsupportedMimeTypeError",
    "FileValidationError",
    "FileRecordNotFoundError",
    "VirusDetectedError",
    "AntivirusUnavailableError",
]