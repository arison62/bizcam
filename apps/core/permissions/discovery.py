# apps/core/permissions/discovery.py
"""
Auto-découverte des permissions.
Parcourt toutes les applications installées et importe leurs modules `permissions.py`.
"""

from __future__ import annotations

import importlib
import logging

from django.apps import apps as django_apps

logger = logging.getLogger(__name__)

_DISCOVERED = False


def discover_all_permissions(*, force: bool = False) -> None:
    """
    Importe le module `<app>.permissions` de chaque application installée.
    Idempotent, sauf si `force=True` (utile après un reset pour les tests).
    """
    global _DISCOVERED
    if _DISCOVERED and not force:
        return

    for app_config in django_apps.get_app_configs():
        module_name = f"{app_config.name}.permissions"
        try:
            module = importlib.import_module(module_name)
        except ModuleNotFoundError as exc:
            if exc.name == module_name:
                continue  # L'application n'a pas de fichier permissions.py
            logger.error("Échec de l'import de %s.", module_name)
            raise
        
        if force:
            importlib.reload(module)
            
        logger.debug("Permissions découvertes pour %s.", app_config.name)

    _DISCOVERED = True