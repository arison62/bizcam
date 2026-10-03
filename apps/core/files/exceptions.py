# apps/core/files/exceptions.py
"""
Exceptions spécifiques au domaine des fichiers.
"""

import logging

from apps.core.exceptions import BusinessError

logger = logging.getLogger(__name__)


class FileError(BusinessError):
    """Exception de base pour le module des fichiers."""
    default_code = "file_error"
    http_status = 422


class FileProfileNotFoundError(FileError):
    """Profil de stockage introuvable dans la configuration."""
    default_message = "Profil de stockage inconnu."
    default_code = "file_profile_not_found"
    http_status = 404


class FileStorageNotFoundError(FileError):
    """Backend de stockage configuré introuvable."""
    default_message = "Storage backend introuvable."
    default_code = "file_storage_not_found"
    http_status = 500


class FileTooLargeError(FileError):
    """La taille du fichier dépasse la limite autorisée par le profil."""
    default_message = "Fichier trop volumineux."
    default_code = "file_too_large"
    http_status = 413


class UnsupportedMimeTypeError(FileError):
    """Le type MIME du fichier n'est pas autorisé par le profil."""
    default_message = "Type MIME non autorisé."
    default_code = "unsupported_mime_type"
    http_status = 415


class FileValidationError(FileError):
    """Le fichier est sémantiquement ou structurellement invalide (ex: vide, image corrompue)."""
    default_message = "Fichier invalide."
    default_code = "file_validation_error"
    http_status = 422


class FileRecordNotFoundError(FileError):
    """Les métadonnées du fichier sont introuvables en base de données."""
    default_message = "Fichier introuvable."
    default_code = "file_record_not_found"
    http_status = 404


class VirusDetectedError(FileError):
    """L'antivirus a détecté un contenu malveillant."""
    default_message = "Fichier rejeté : contenu malveillant."
    default_code = "virus_detected"
    http_status = 400


class AntivirusUnavailableError(FileError):
    """L'antivirus est injoignable (rejet de l'upload par mesure de sécurité)."""
    default_message = "Service antivirus indisponible."
    default_code = "antivirus_unavailable"
    http_status = 503