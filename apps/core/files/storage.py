"""
apps/core/files/storage.py — Bridge between settings and Django Storage.

The files module owns no storage configuration. All aliases come from
Django's ``STORAGES`` setting and all business policies come from
``BIZCAM_FILE_PROFILES`` in the project settings.
"""

from typing import Any

from django.conf import settings
from django.core.files.storage import InvalidStorageError, Storage, storages

from apps.core.files.exceptions import (
    FileProfileNotFoundError,
    FileStorageNotFoundError,
)


def get_profile_config(name: str) -> dict[str, Any]:
    """Return the configured BizCam file profile."""
    profiles = getattr(settings, "BIZCAM_FILE_PROFILES", {})
    config = profiles.get(name)
    if config is None:
        raise FileProfileNotFoundError(
            f"Profile '{name}' not configured in BIZCAM_FILE_PROFILES."
        )
    return config


def get_storage(alias: str) -> Storage:
    """Return the Django Storage instance registered under ``alias``."""
    try:
        return storages[alias]
    except InvalidStorageError as exc:
        raise FileStorageNotFoundError(
            f"Storage alias '{alias}' not configured in STORAGES."
        ) from exc


def get_storage_for_profile(profile_name: str) -> Storage:
    """Resolve the storage alias from a profile and return its Django Storage."""
    config = get_profile_config(profile_name)
    alias = config.get("STORAGE", "default")
    return get_storage(alias)


def list_profiles() -> list[str]:
    """Return all configured BizCam file profile names."""
    return sorted(getattr(settings, "BIZCAM_FILE_PROFILES", {}).keys())
