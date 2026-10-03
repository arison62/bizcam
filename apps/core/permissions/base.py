# apps/core/permissions/base.py
"""
Fondation du système RBAC en mémoire.
Déclare le descripteur `Permission` et son registre `PermissionRegistry`.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Permission:
    """
    Descripteur immuable d'une permission.
    
    `code` : format strict `domaine.ressource.action` (ex. `sales.orders.read`).
    `platform_only` : si True, réservé aux super-utilisateurs, non assignable via RBAC tenant.
    """

    code: str
    resource: str
    action: str
    description: str
    platform_only: bool = False

    def __post_init__(self) -> None:
        parts = self.code.split(".")
        if len(parts) < 3:
            raise ValueError(
                f"Le code de permission {self.code!r} doit suivre le format 'domaine.ressource.action'."
            )
        
        resource, action = parts[-2], parts[-1]
        if (resource, action) != (self.resource, self.action):
            raise ValueError(
                f"Le code {self.code!r} ne correspond pas à "
                f"resource={self.resource!r} / action={self.action!r}."
            )


class PermissionRegistry:
    """
    Registre global des permissions peuplé au démarrage de Django.
    """

    _permissions: dict[str, Permission] = {}

    @classmethod
    def register(cls, *permissions: Permission) -> None:
        for perm in permissions:
            if perm.code in cls._permissions:
                raise ValueError(f"Permission dupliquée détectée : {perm.code}")
            cls._permissions[perm.code] = perm

    @classmethod
    def get_all(cls) -> list[Permission]:
        return list(cls._permissions.values())

    @classmethod
    def get_by_code(cls, code: str) -> Permission | None:
        return cls._permissions.get(code)

    @classmethod
    def exists(cls, code: str) -> bool:
        return code in cls._permissions

    @classmethod
    def _reset_for_tests(cls) -> None:
        """Réservé aux tests : vide le registre."""
        cls._permissions.clear()