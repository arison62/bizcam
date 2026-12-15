# apps/iam/permissions.py
"""
Registre déclaratif des permissions atomiques du domaine IAM.
Format standardisé : domaine.ressource.action
"""

from __future__ import annotations

from apps.core.permissions.base import Permission, PermissionRegistry

IAM_PERMISSIONS = [
    # Membres (Appartenance à une organisation)
    Permission("iam.members.read",   "members", "read",   "Lire les membres de l'organisation"),
    Permission("iam.members.create", "members", "create", "Inviter ou créer un membre dans l'organisation"),
    Permission("iam.members.update", "members", "update", "Mettre à jour le statut ou les attributs d'un membre"),
    Permission("iam.members.revoke", "members", "revoke", "Révoquer l'accès d'un membre à l'organisation"),

    # Rôles (Profils métier & Affectations)
    Permission("iam.roles.read",     "roles", "read",     "Lister et consulter les rôles"),
    Permission("iam.roles.create",   "roles", "create",   "Créer des rôles personnalisés"),
    Permission("iam.roles.update",   "roles", "update",   "Modifier ou désactiver des rôles personnalisés"),
    Permission("iam.roles.delete",   "roles", "delete",   "Supprimer des rôles personnalisés"),
    Permission("iam.roles.assign",   "roles", "assign",   "Assigner ou révoquer un rôle sur un membre"),
    Permission("iam.roles.delegate", "roles", "delegate", "Déléguer l'assignation de rôles à des acteurs de rang inférieur"),

    # Organisations (Pluriel aligné avec OrganizationService)
    Permission("iam.organizations.read",       "organizations", "read",       "Lire la hiérarchie de l'organisation"),
    Permission("iam.organizations.update",     "organizations", "update",     "Mettre à jour les attributs de l'organisation"),
    Permission("iam.organizations.create",     "organizations", "create",     "Créer des sous-organisations"),
    Permission("iam.organizations.deactivate", "organizations", "deactivate", "Désactiver ou suspendre une organisation"),
    Permission("iam.organizations.reactivate", "organizations", "reactivate", "Réactiver une organisation suspendue"),

    # Permissions strictement réservées à la plateforme (Superusers)
    Permission(
        "iam.platform.impersonate",
        "platform",
        "impersonate",
        "Usurper l'identité d'un utilisateur pour le support",
        platform_only=True,
    ),
]

for perm in IAM_PERMISSIONS:
    if not PermissionRegistry.exists(perm.code):
        PermissionRegistry.register(perm)