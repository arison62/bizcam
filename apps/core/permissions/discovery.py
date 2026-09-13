"""
apps/core/permissions/discovery.py — Auto-discovery of permissions.

Scans every app in INSTALLED_APPS for a `permissions.py` module and imports it.

Missing module → silently ignored (app has no permissions).
Broken import → re-raised (a broken `permissions.py` must not silently drop a domain).
"""

from __future__ import annotations

import importlib
import logging

from django.conf import settings

logger = logging.getLogger(__name__)

_DISCOVERED = False


def discover_all_permissions(*, force: bool = False) -> None:
    """Discover and register permissions. Idempotent.

    `force=True` reloads each `permissions.py` module so a cleared registry
    (after `_reset_for_tests()`) is actually repopulated.
    """
    global _DISCOVERED
    if _DISCOVERED and not force:
        return

    for app_config in settings.INSTALLED_APPS:
        app_module_path = app_config if isinstance(app_config, str) else app_config.name
        module_name = f"{app_module_path}.permissions"
        try:
            module = importlib.import_module(module_name)
        except ModuleNotFoundError as exc:
            if exc.name == module_name:
                continue  # app has no permissions.py — normal
            logger.error("permissions.py of %s failed to import.", app_module_path)
            raise
        if force:
            importlib.reload(module)
        logger.debug("Permissions discovered for %s.", app_module_path)

    _DISCOVERED = True