"""
apps/core/files/exceptions.py — File domain exceptions.

All inherit from `BusinessError` for uniform HTTP mapping and frontend codes.
"""

from apps.core.exceptions import BusinessError


class FileError(BusinessError):
    """Base exception for the file module."""
    default_code = "file_error"
    http_status = 422


class FileProfileNotFoundError(FileError):
    default_message = "Profil de stockage inconnu."
    default_code = "file_profile_not_found"
    http_status = 404


class FileStorageNotFoundError(FileError):
    default_message = "Storage backend introuvable."
    default_code = "file_storage_not_found"
    http_status = 500


class FileTooLargeError(FileError):
    default_message = "Fichier trop volumineux."
    default_code = "file_too_large"
    http_status = 413


class UnsupportedMimeTypeError(FileError):
    default_message = "Type MIME non autorisé."
    default_code = "unsupported_mime_type"
    http_status = 415


class FileValidationError(FileError):
    """Invalid file: empty, corrupt image, bad rendition spec, etc."""
    default_message = "Fichier invalide."
    default_code = "file_validation_error"
    http_status = 422


class FileRecordNotFoundError(FileError):
    """File record not found in DB (distinct from storage-level FileNotFoundError)."""
    default_message = "Fichier introuvable."
    default_code = "file_record_not_found"
    http_status = 404


class VirusDetectedError(FileError):
    default_message = "Fichier rejeté : contenu malveillant."
    default_code = "virus_detected"
    http_status = 400


class AntivirusUnavailableError(FileError):
    """Fail-closed: upload refused if antivirus is unreachable."""
    default_message = "Service antivirus indisponible."
    default_code = "antivirus_unavailable"
    http_status = 503