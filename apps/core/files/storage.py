# apps/core/files/storage.py
"""
Pont entre la configuration métier (settings) et l'infrastructure de stockage Django (Storage).
"""

import logging
from typing import Any

from django.conf import settings
from django.core.files.storage import Storage, storages, InvalidStorageError

from apps.core.files.exceptions import (
    FileProfileNotFoundError,
    FileStorageNotFoundError,
)

logger = logging.getLogger(__name__)


def get_profile_config(name: str) -> dict[str, Any]:
    """Retourne la configuration du profil de fichier demandé."""
    profiles = getattr(settings, "BIZCAM_FILE_PROFILES", {})
    config = profiles.get(name)
    if config is None:
        raise FileProfileNotFoundError(
            f"Profil '{name}' introuvable dans BIZCAM_FILE_PROFILES."
        )
    return config


def get_storage(alias: str) -> Storage:
    """Retourne l'instance de Django Storage associée à l'alias."""
    try:
        return storages[alias]
    except InvalidStorageError as exc:
        raise FileStorageNotFoundError(
            f"Alias de stockage '{alias}' introuvable dans STORAGES."
        ) from exc


def get_storage_for_profile(profile_name: str) -> Storage:
    """Résout l'alias de stockage depuis un profil et retourne l'instance Storage correspondante."""
    config = get_profile_config(profile_name)
    alias = config.get("STORAGE", "default")
    return get_storage(alias)


def list_profiles() -> list[str]:
    """Retourne la liste ordonnée des noms de profils configurés."""
    return sorted(getattr(settings, "BIZCAM_FILE_PROFILES", {}).keys())