# apps/iam/models/__init__.py
"""
Point d'entrée des modèles du domaine IAM.
Expose tous les modèles pour la détection et les migrations Django.
"""

from apps.iam.models.user import User
from apps.iam.models.organization import Organization
from apps.iam.models.permission import Permission
from apps.iam.models.role import Role, RolePermission
from apps.iam.models.membership import Membership
from apps.iam.models.role_assignment import RoleAssignment
from apps.iam.models.session import Device, DjangoSessionMeta, MFADevice, PasswordResetToken

__all__ = [
    "User",
    "Organization",
    "Permission",
    "Role",
    "RolePermission",
    "Membership",
    "RoleAssignment",
    "Device",
    "DjangoSessionMeta",
    "MFADevice",
    "PasswordResetToken",
]