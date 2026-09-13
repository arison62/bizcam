"""
apps/iam/managers.py — UserManager.

Responsibilities:
- Guarantee a User cannot be persisted without email or phone.
- Provide create_user / create_superuser for Django's `createsuperuser` command.

Business logic (invitations, Membership creation, event emission) lives in
`apps.iam.services`, never here.
"""

from __future__ import annotations

from typing import Any, Optional

from django.contrib.auth.base_user import BaseUserManager
from django.contrib.auth.hashers import make_password


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create_user(
        self,
        *,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        password: Optional[str] = None,
        **extra_fields: Any,
    ):
        if not email and not phone:
            raise ValueError("A User must have at least an email or a phone.")

        if email:
            email = self.normalize_email(email)
        user = self.model(email=email, phone=phone, **extra_fields)
        user.password = make_password(password)
        user.full_clean(exclude=["password"])
        user.save(using=self._db)
        return user

    def create_user(
        self,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        password: Optional[str] = None,
        **extra_fields: Any,
    ):
        """Standard application-level creation — email OR phone is enough."""
        extra_fields.setdefault("is_active", True)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(email=email, phone=phone, password=password, **extra_fields)

    def create_superuser(
        self,
        email: Optional[str] = None,
        password: Optional[str] = None,
        **extra_fields: Any,
    ):
        """Called by `manage.py createsuperuser` (USERNAME_FIELD='email').

        A BizCam superuser is a platform-level account: it bypasses RBAC
        (see `User.has_perm`) and requires no Membership.
        """
        if not email:
            raise ValueError("createsuperuser requires an email (USERNAME_FIELD='email').")

        extra_fields.setdefault("is_active", True)
        extra_fields["is_superuser"] = True
        return self._create_user(email=email, password=password, **extra_fields)