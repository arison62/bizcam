# apps/core/apps.py
"""
Configuration de l'application Core.
"""

from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.core"
    label = "core"
    verbose_name = "Core"

    def ready(self):
        from apps.core.permissions.discovery import discover_all_permissions
        
        # Peuple le registre en mémoire au démarrage de l'application
        discover_all_permissions()