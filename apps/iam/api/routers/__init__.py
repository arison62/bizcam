# apps/iam/api/routers/__init__.py
"""
Registre unique des routeurs IAM.
Chaque phase de la feuille de route ajoute une ligne à `ROUTERS`.
"""

from __future__ import annotations

from apps.iam.api.routers.auth import router as auth_router

ROUTERS = (
    ("/auth", auth_router),
    # P2 : ("/me", me_router),
    # P3 : ("/organizations", organizations_router),
    # P4 : ("/roles", roles_router), ("/permissions", permissions_router),
    # P5 : ("/members", members_router), ("/role-assignments", role_assignments_router),
    # P6 : ("/authorization", authorization_router), ("/platform", platform_router),
)


def register_iam_routers(api) -> None:
    """À appeler depuis `configs/urls.py`, avant `api.urls` (idempotent)."""
    existing_prefixes = {prefix for prefix, _ in getattr(api, "_routers", [])}
    for prefix, router in ROUTERS:
        normalized = f"/{prefix.strip('/')}"
        if normalized not in existing_prefixes and prefix.strip("/") not in existing_prefixes:
            api.add_router(normalized, router)