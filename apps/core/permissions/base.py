"""
apps/core/permissions/base.py — RBAC foundation.

Declares the in-memory `Permission` descriptor and its `PermissionRegistry`.
Only mechanism lives here; each domain declares its permissions in
`<app>/permissions.py`.

Note: `Permission` (this module, in-memory) is distinct from
`apps.iam.models.Permission` (DB row). Import with an alias if both are
needed: `Permission as PermissionDef`.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Permission:
    """Immutable capability descriptor. `code` follows `domain.resource.action`.

    `platform_only=True`: the organizational authorization engine
    (`apps.iam.services.authorization_service`) refuses this permission for
    any role, regardless of rank — only `user.is_superuser` can exercise it.
    """

    code: str
    resource: str
    action: str
    description: str
    platform_only: bool = False


class PermissionRegistry:
    """Process-global registry populated at startup by `discover_all_permissions()`.

    Class-level dict (not an injected instance) to avoid circular imports —
    same pattern as `EventBus`.
    """

    _permissions: dict[str, Permission] = {}

    @classmethod
    def register(cls, *permissions: Permission) -> None:
        for perm in permissions:
            if perm.code in cls._permissions:
                raise ValueError(f"Duplicate permission: {perm.code}")
            cls._permissions[perm.code] = perm

    @classmethod
    def get_all(cls) -> list[Permission]:
        return list(cls._permissions.values())

    @classmethod
    def get_by_code(cls, code: str) -> Permission | None:
        return cls._permissions.get(code)

    @classmethod
    def _reset_for_tests(cls) -> None:
        """Tests only. Does not reset `discovery._DISCOVERED`."""
        cls._permissions.clear()