# apps/core/permissions/__init__.py
"""
Interface publique du module des permissions et déclaration des permissions du domaine Core.
Le mécanisme de découverte (discover_all_permissions) chargera ce fichier automatiquement.
"""

from apps.core.permissions.base import Permission, PermissionRegistry
from apps.core.permissions.discovery import discover_all_permissions

# =============================================================================
# Déclaration des permissions propres à l'infrastructure (Core)
# =============================================================================
CORE_PERMISSIONS = [
    # Audit & Sécurité
    Permission("core.audit.read", "audit", "read", "Consulter le journal d'audit métier (AuditLog)"),
    Permission("core.security.read", "security", "read", "Consulter les événements de sécurité"),

    # Outbox & Événements asynchrones
    Permission("core.outbox.read", "outbox", "read", "Consulter l'état de la file d'événements"),
    Permission("core.outbox.retry", "outbox", "retry", "Relancer manuellement un événement échoué"),

    # Fichiers
    Permission("core.files.read", "files", "read", "Consulter l'ensemble des fichiers stockés"),
    Permission("core.files.delete", "files", "delete", "Forcer la suppression physique de fichiers"),
]

# Enregistrement immédiat lors du chargement du module
for perm in CORE_PERMISSIONS:
    if not PermissionRegistry.exists(perm.code):
        PermissionRegistry.register(perm)

# =============================================================================
# API Publique
# =============================================================================
__all__ = [
    "Permission",
    "PermissionRegistry",
    "discover_all_permissions",
]